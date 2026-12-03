"""AquaSense AI server (FastAPI).

The ESP32 POSTs ``{"device", "moisture", "pump"}`` to ``/predict`` and expects ``{"pump": 0|1}``.
The firmware's own rules always win (moisture < 30 % -> ON, >= 60 % -> OFF, 60 s max run,
2 min lock-out); the server only decides inside the 30-60 % band.

``/predict`` never waits for the database, the weather API or the e-mail API, so it keeps
answering when any of them is down. Run with ONE worker (state lives in memory).
"""
from __future__ import annotations

import csv
import hmac
import io
import logging
import threading
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from . import __version__
from .alerts import PUMP_NO_EFFECT, AlertSender, pump_no_effect_message
from .config import Settings, get_settings
from .db import READING_COLUMNS, Database, Recorder
from .faults import FaultConfig, FaultDetector
from .manual import AUTO, ON, ManualControl
from .hourly import INSUFFICIENT, ForecastResult, compute_forecast
from .models import ModelStore, get_store
from .rules import Decision, decide
from .weather import ATTRIBUTION, ATTRIBUTION_URL, WeatherClient

log = logging.getLogger("aquasense")


# ---------------------------------------------------------------- app context
@dataclass
class AppContext:
    settings: Settings
    store: ModelStore
    weather: WeatherClient
    recorder: Recorder
    alerts: AlertSender
    detector: FaultDetector
    clock: Callable[[], datetime]
    lock: threading.Lock = field(default_factory=threading.Lock)
    manual: ManualControl = field(default_factory=ManualControl)


def build_context(
    settings: Optional[Settings] = None,
    store: Optional[ModelStore] = None,
    weather=None,
    recorder: Optional[Recorder] = None,
    alerts=None,
    clock: Optional[Callable[[], datetime]] = None,
) -> AppContext:
    settings = settings or get_settings()
    clock = clock or (lambda: datetime.now(timezone.utc))
    if recorder is None:
        recorder = Recorder(
            Database(settings.database_url),
            flush_seconds=settings.db_flush_seconds,
            retention_days=settings.retention_days,
            clock=clock,
        )
    return AppContext(
        settings=settings,
        store=store or get_store(),
        weather=weather or WeatherClient(settings),
        recorder=recorder,
        alerts=alerts or AlertSender(settings),
        detector=FaultDetector(FaultConfig.from_settings(settings)),
        clock=clock,
        manual=ManualControl(settings.manual_max_minutes),
    )


# ------------------------------------------------------------- request models
class PredictIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    device: str = Field(min_length=1, max_length=64)
    moisture: float = Field(ge=0, le=100, allow_inf_nan=False)    # calibrated percent
    pump: Literal[0, 1]                                           # pump state the device reports


def _ctx(request: Request) -> AppContext:
    return request.app.state.ctx


MIN_ADMIN_TOKEN_LENGTH = 16


def _same(given: Optional[str], expected: Optional[str]) -> bool:
    return bool(given) and bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


def _bearer(authorization: Optional[str]) -> Optional[str]:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def _admin_token(request: Request) -> Optional[str]:
    token = _ctx(request).settings.admin_token
    return token if token and len(token) >= MIN_ADMIN_TOKEN_LENGTH else None   # a short token is no token


def require_key(request: Request, x_api_key: Optional[str] = Header(default=None, alias="X-API-Key")) -> None:
    """The ESP32's key (POST /predict)."""
    expected = _ctx(request).settings.device_api_key
    if not expected:
        raise HTTPException(status_code=503, detail="server API key is not configured")
    if not _same(x_api_key, expected):
        raise HTTPException(status_code=401, detail="invalid or missing API key")


def require_reader(request: Request, x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
                   authorization: Optional[str] = Header(default=None)) -> None:
    """Read endpoints: the website's admin token, or the device key (curl, scripts)."""
    settings = _ctx(request).settings
    if not settings.device_api_key and not _admin_token(request):
        raise HTTPException(status_code=503, detail="server API key is not configured")
    if _same(_bearer(authorization), _admin_token(request)) or _same(x_api_key, settings.device_api_key):
        return
    raise HTTPException(status_code=401, detail="invalid or missing credentials")


def require_admin(request: Request, authorization: Optional[str] = Header(default=None)) -> None:
    """Website login and manual control: the admin token only (the device key is not enough)."""
    expected = _admin_token(request)
    if not expected:
        raise HTTPException(status_code=503, detail="ADMIN_TOKEN is not configured (min. 16 characters)")
    if not _same(_bearer(authorization), expected):
        raise HTTPException(status_code=401, detail="invalid or missing admin token")


class ManualIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device: str = Field(min_length=1, max_length=64)
    action: Literal["on", "off", "auto"]
    minutes: Optional[int] = Field(default=None, ge=1, le=1440)


# ------------------------------------------------------------------- decision
def process_reading(ctx: AppContext, device: str, moisture: float, pump_reported: int) -> Decision:
    now = ctx.clock()

    weather = None
    try:
        weather = ctx.weather.get()                 # cache only, never waits for the network
    except Exception:
        log.exception("weather lookup failed")
    temp = weather.temperature if weather else None
    humidity = weather.humidity if weather else None
    rain_prob = weather.rain_prob if weather else None

    with ctx.lock:
        rec = ctx.recorder
        rec.observe(device, now, moisture)          # the current reading is part of the history

        forecast = ForecastResult(INSUFFICIENT, None, None)
        try:
            forecast = compute_forecast(ctx.store, rec.forecast_readings(device), now)
        except Exception:
            log.exception("forecast failed")

        p_irrigate = None
        if weather is not None and weather.has_model_inputs:
            try:
                p_irrigate = ctx.store.predict_irrigation(moisture, temp, humidity)
            except Exception:
                log.exception("model 1 failed")

        decision = decide(
            moisture,
            rain_prob=rain_prob,
            forecast_2h=forecast.at(2),
            p_irrigate=p_irrigate,
            rain_prob_threshold=ctx.settings.rain_prob_threshold,
        )
        override = ctx.manual.get(device, now)
        if override is not None:                    # set from the website; replaces the decision only
            decision = Decision(1 if override.action == ON else 0, f"manual_{override.action}")

        state = rec.fault_state(device)
        previous_alert_ts = state.last_alert_ts
        fault = ctx.detector.observe(state, now, moisture, pump_reported)
        rec.mark_fault_dirty(device)

        rec.add_row({
            "ts_utc": now,
            "device": device,
            "moisture": float(moisture),
            "pump_reported": int(pump_reported),
            "pump_decision": decision.pump,
            "reason": decision.reason,
            "temp": temp,
            "humidity": humidity,
            "rain_prob": rain_prob,
            "p_irrigate": p_irrigate,
            "forecast_2h": forecast.at(2),
            "forecast_4h": forecast.at(4),
            "forecast_6h": forecast.at(6),
            "forecast_12h": forecast.at(12),
            "eta_below_30_h": forecast.eta_below_30_h,
            "fault_flag": fault.fault_flag,
            "model_versions": ctx.store.version_tag(),
        })

    if fault.alert:
        _send_pump_alert(ctx, device, fault.consecutive_failures, moisture, now, previous_alert_ts)
    return decision


def _send_pump_alert(ctx: AppContext, device: str, failures: int, moisture: float,
                     now: datetime, previous_alert_ts: Optional[datetime]) -> None:
    cfg = ctx.detector.cfg
    subject, text = pump_no_effect_message(device, failures, moisture, now, cfg.min_rise, cfg.window_seconds)

    def done(outcome) -> None:
        ctx.recorder.add_alert({"ts_utc": now, "device": device, "kind": PUMP_NO_EFFECT,
                                "status": outcome.status, "detail": outcome.detail[:500]})
        if outcome.status == "failed":              # not delivered: let the next failed cycle try again
            with ctx.lock:
                state = ctx.recorder.fault_state(device)
                if state.last_alert_ts == now:
                    state.last_alert_ts = previous_alert_ts
                    ctx.recorder.mark_fault_dirty(device)

    ctx.alerts.send_async(subject, text, on_done=done)


# --------------------------------------------------------------------- output
def _jsonable(row: dict) -> dict:
    out = dict(row)
    ts = out["ts_utc"]
    out["ts_utc"] = ts.isoformat()
    return out


# ------------------------------------------------------------------------ app
def create_app(ctx: Optional[AppContext] = None) -> FastAPI:
    ctx = ctx or build_context()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        ctx.store.load()                 # models load once, memory is printed
        ctx.recorder.start()
        ctx.weather.get()                # warms the weather cache in the background
        yield
        ctx.recorder.stop()              # final flush

    app = FastAPI(title="AquaSense AI server", version=__version__, lifespan=lifespan)
    app.state.ctx = ctx

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        # The default handler echoes the offending input back; for ``NaN`` that cannot even be
        # serialised (-> HTTP 500). Report only where and why the request is wrong.
        problems = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return JSONResponse({"detail": problems}, status_code=422)

    if ctx.settings.allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(ctx.settings.allowed_origins),
            allow_methods=["GET", "POST"],
            allow_headers=["X-API-Key", "Authorization", "Content-Type"],
        )

    @app.get("/health")
    def health() -> dict:
        """Cheap liveness check for Render. Deliberately does NOT touch the database
        (a probe every few seconds would keep a scale-to-zero database awake)."""
        weather_error = getattr(ctx.weather, "last_error", None)
        return {
            "status": "ok",
            "version": __version__,
            "models_loaded": ctx.store.loaded,
            "storage": ctx.recorder.status(),
            "weather": {"enabled": ctx.settings.weather_enabled, "last_error": weather_error,
                        "attribution": ATTRIBUTION, "url": ATTRIBUTION_URL},
            "time_utc": ctx.clock().isoformat(),
        }

    @app.post("/predict", dependencies=[Depends(require_key)])
    def predict(body: PredictIn) -> JSONResponse:
        decision = process_reading(ctx, body.device, body.moisture, body.pump)
        reply = {"pump": decision.pump}                   # the firmware parses this with indexOf('"pump":1')
        if decision.reason in ("manual_on", "manual_off"):
            reply["manual"] = 1                           # tells the firmware this answer is a manual command
        return JSONResponse(reply)

    @app.get("/api/latest", dependencies=[Depends(require_reader)])
    def latest(device: Optional[str] = None) -> dict:
        row = ctx.recorder.latest(device)
        if row is None:                                    # e.g. right after a restart
            rows, _ = ctx.recorder.recent(1, device)
            row = rows[0] if rows else None
        if row is None:
            raise HTTPException(status_code=404, detail="no readings yet")
        out = _jsonable(row)
        out["age_seconds"] = max(0.0, (ctx.clock() - row["ts_utc"]).total_seconds())
        return out

    @app.get("/api/logs", dependencies=[Depends(require_reader)])
    def logs(limit: int = Query(100, ge=1, le=1000), device: Optional[str] = None) -> dict:
        rows, source = ctx.recorder.recent(limit, device)
        return {"source": source, "count": len(rows), "rows": [_jsonable(r) for r in rows]}

    @app.get("/api/export.csv", dependencies=[Depends(require_reader)])
    def export_csv() -> StreamingResponse:
        def generate():
            buffer = io.StringIO()
            writer = csv.writer(buffer)
            writer.writerow(READING_COLUMNS)
            yield buffer.getvalue()
            for row in ctx.recorder.iter_export():
                buffer.seek(0)
                buffer.truncate()
                out = _jsonable(row)
                writer.writerow(["" if out.get(c) is None else out.get(c) for c in READING_COLUMNS])
                yield buffer.getvalue()

        return StreamingResponse(
            generate(), media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="aquasense_readings.csv"'},
        )

    # ---------------------------------------------------------- website: login + manual pump
    def manual_state(device: str) -> dict:
        now = ctx.clock()
        item = ctx.manual.get(device, now)
        return {
            "device": device,
            "mode": item.action if item else AUTO,
            "until": item.until.isoformat() if item else None,
            "seconds_left": max(0, int((item.until - now).total_seconds())) if item else None,
            "max_minutes": ctx.manual.max_minutes,
        }

    @app.get("/api/me", dependencies=[Depends(require_admin)])
    def me() -> dict:
        """Lets the website check a pasted admin token before it stores it for the session."""
        return {"role": "admin", "max_manual_minutes": ctx.manual.max_minutes}

    @app.get("/api/manual", dependencies=[Depends(require_admin)])
    def get_manual(device: str = Query(min_length=1, max_length=64)) -> dict:
        return manual_state(device)

    @app.post("/api/manual", dependencies=[Depends(require_admin)])
    def set_manual(body: ManualIn) -> dict:
        now = ctx.clock()
        if body.action != AUTO:
            if body.minutes is None or not 1 <= body.minutes <= ctx.manual.max_minutes:
                raise HTTPException(status_code=422, detail=f"minutes must be between 1 and {ctx.manual.max_minutes}")
        ctx.manual.set(body.device, body.action, body.minutes or 0, now)
        ctx.recorder.add_alert({"ts_utc": now, "device": body.device, "kind": "manual_command", "status": "set",
                                "detail": f"{body.action}" + (f" for {body.minutes} min" if body.action != AUTO else "")})
        return manual_state(body.device)

    return app


app = create_app()

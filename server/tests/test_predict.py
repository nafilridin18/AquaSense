"""The HTTP API end to end: auth, validation, decisions, outages, faults, storage, CORS."""
import csv
import io
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.config import load_settings
from app.db import READING_COLUMNS, Database
from app.main import create_app
from app.weather import Weather, WeatherClient
from helpers import KEY, T0, Clock, CountingDB, FakeAlerts, FakeWeather

UTC = timezone.utc
FIXTURE = json.loads((Path(__file__).resolve().parent.parent / "models" / "forecast" / "parity_fixture.json").read_text())


def post(client, moisture, pump=0, device="aquasense-1", headers=KEY):
    return client.post("/predict", json={"device": device, "moisture": moisture, "pump": pump}, headers=headers)


class StubStore:
    """Controllable models: fixed Model 1 probability and fixed Model 2 forecast."""
    loaded = True

    def __init__(self, p=0.9, forecast=None):
        self.p = p
        self._forecast = forecast

    def load(self):
        pass

    def predict_irrigation(self, moisture, temp, humidity):
        return self.p

    def forecast(self, series):
        return self._forecast

    def version_tag(self):
        return "stub"


def seed_flat_history(ctx, value=45.0, hours=26):
    """Hourly history so that Model 2 has its 25 hours (one reading per hour, 10 min past the hour)."""
    base = ctx.clock().replace(minute=0, second=0, microsecond=0)
    for h in range(hours, 0, -1):
        ctx.recorder.observe("aquasense-1", base - timedelta(hours=h) + timedelta(minutes=10), value)


# ------------------------------------------------------------------------------ auth
@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}, {"X-API-Key": ""}])
def test_predict_needs_the_right_key(make_app, headers):
    client, ctx, _ = make_app()
    assert post(client, 40, headers=headers).status_code == 401
    assert ctx.recorder.pending_rows() == 0                      # nothing was recorded


@pytest.mark.parametrize("path", ["/api/latest", "/api/logs", "/api/export.csv"])
def test_data_endpoints_need_the_key(make_app, path):
    client, _, _ = make_app()
    post(client, 40)
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get(path, headers=KEY).status_code == 200


def test_server_without_a_configured_key_refuses_everything(make_app):
    client, _, _ = make_app(device_api_key=None)
    assert post(client, 40, headers={"X-API-Key": "anything"}).status_code == 503
    assert client.get("/api/latest", headers={"X-API-Key": "anything"}).status_code == 503


def test_health_is_public_and_cheap(make_app):
    client, _, _ = make_app()
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["models_loaded"] is True
    assert body["weather"]["attribution"] == "Weather data by Open-Meteo.com"
    assert "storage" in body and "time_utc" in body


# ------------------------------------------------------------------------ validation
@pytest.mark.parametrize("payload", [
    {},
    {"device": "d", "moisture": 40},                                  # no pump
    {"moisture": 40, "pump": 0},                                      # no device
    {"device": "", "moisture": 40, "pump": 0},
    {"device": "x" * 65, "moisture": 40, "pump": 0},
    {"device": "d", "moisture": -1, "pump": 0},
    {"device": "d", "moisture": 100.1, "pump": 0},
    {"device": "d", "moisture": "wet", "pump": 0},
    {"device": "d", "moisture": 40, "pump": 2},
    {"device": "d", "moisture": 40, "pump": "on"},
    {"device": "d", "moisture": None, "pump": 0},
])
def test_invalid_payload_is_422_and_not_recorded(make_app, payload):
    client, ctx, _ = make_app()
    assert client.post("/predict", json=payload, headers=KEY).status_code == 422
    assert ctx.recorder.pending_rows() == 0


def test_nan_and_garbage_bodies_are_rejected(make_app):
    client, _, _ = make_app()
    for raw in (b'{"device":"d","moisture":NaN,"pump":0}', b"not json", b""):
        r = client.post("/predict", content=raw, headers={**KEY, "Content-Type": "application/json"})
        assert r.status_code == 422 and "detail" in r.json()


def test_extra_fields_are_ignored_and_integers_are_fine(make_app):
    client, _, _ = make_app()
    r = client.post("/predict", json={"device": "d", "moisture": 42, "pump": 0, "rssi": -60, "fw": "v6"}, headers=KEY)
    assert r.status_code == 200


def test_reply_is_exactly_what_the_firmware_parses(make_app):
    client, _, _ = make_app()
    for moisture, pump in ((10, 1), (90, 0)):
        r = post(client, moisture)
        assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
        assert r.content == b'{"pump":%d}' % pump                       # compact: the firmware uses indexOf('"pump":1')
        assert r.json() == {"pump": pump}


# --------------------------------------------------------------------------- decisions
def test_hard_rules_override_rain_forecast_and_model(make_app):
    stub = StubStore(p=0.0, forecast={2: 99.0, 4: 99.0, 6: 99.0, 12: 99.0, 24: 99.0})
    client, ctx, _ = make_app(weather=FakeWeather(Weather(30.0, 60.0, 100.0, "t")), store_override=stub)
    seed_flat_history(ctx)
    assert post(client, 20).json() == {"pump": 1} and ctx.recorder.latest()["reason"] == "hard_low"
    stub2 = StubStore(p=1.0, forecast={2: 1.0, 4: 1.0, 6: 1.0, 12: 1.0, 24: 1.0})
    client, ctx, _ = make_app(weather=FakeWeather(Weather(30.0, 60.0, 0.0, "t")), store_override=stub2)
    seed_flat_history(ctx)
    assert post(client, 75).json() == {"pump": 0} and ctx.recorder.latest()["reason"] == "hard_high"


@pytest.mark.parametrize("moisture,pump", [(29.9, 1), (30.0, None), (59.9, None), (60.0, 0)])
def test_the_30_60_boundaries(make_app, moisture, pump):
    client, ctx, _ = make_app()
    out = post(client, moisture).json()["pump"]
    reason = ctx.recorder.latest()["reason"]
    if pump is None:
        assert reason not in ("hard_low", "hard_high")              # mid band: the server decides
    else:
        assert out == pump and reason in ("hard_low", "hard_high")


def test_mid_band_rain_expected(make_app):
    client, ctx, _ = make_app(weather=FakeWeather(Weather(30.0, 60.0, 80.0, "t")), store_override=StubStore(p=1.0))
    assert post(client, 45).json() == {"pump": 0}
    assert ctx.recorder.latest()["reason"] == "rain_expected" and ctx.recorder.latest()["rain_prob"] == 80.0


@pytest.mark.parametrize("p,pump", [(0.9, 1), (0.1, 0)])
def test_mid_band_follows_model1(make_app, p, pump):
    client, ctx, _ = make_app(store_override=StubStore(p=p))
    assert post(client, 45).json() == {"pump": pump}
    row = ctx.recorder.latest()
    assert row["reason"] == "model1" and row["p_irrigate"] == p and row["temp"] == 30.0 and row["humidity"] == 60.0


def test_mid_band_forecast_dry_beats_model1(make_app):
    stub = StubStore(p=0.0, forecast={2: 25.0, 4: 20.0, 6: 18.0, 12: 15.0, 24: 15.0})
    client, ctx, _ = make_app(store_override=stub)
    seed_flat_history(ctx, 45.0)
    assert post(client, 45).json() == {"pump": 1}
    row = ctx.recorder.latest()
    assert row["reason"] == "forecast_dry"
    assert (row["forecast_2h"], row["forecast_4h"], row["forecast_6h"], row["forecast_12h"]) == (25.0, 20.0, 18.0, 15.0)
    assert 0 < row["eta_below_30_h"] < 2


def test_mid_band_without_weather_is_safely_off(make_app):
    client, ctx, _ = make_app(weather=FakeWeather(None))
    assert post(client, 45).json() == {"pump": 0}
    row = ctx.recorder.latest()
    assert row["reason"] == "no_weather_safe" and row["temp"] is None and row["p_irrigate"] is None


def test_forecast_through_the_api_matches_the_training_fixture(make_app):
    """Seed 24 hours from the parity fixture, send the 25th as the live reading."""
    values = FIXTURE["hourly_pct"][-25:]
    client, ctx, clock = make_app()
    # the model also sees the clock hour, so the live hour must be the fixture's own local hour
    n = len(FIXTURE["hourly_pct"])
    last_hour = (pd.Timestamp(FIXTURE["start_local"], tz="Asia/Dhaka") + pd.Timedelta(hours=n - 1)).tz_convert("UTC").to_pydatetime()
    for i, v in enumerate(values[:-1]):
        ctx.recorder.observe("aquasense-1", last_hour - timedelta(hours=24 - i) + timedelta(minutes=10), v)
    clock.now = last_hour + timedelta(minutes=45)
    post(client, values[-1])
    row = ctx.recorder.latest()
    for horizon, column in ((2, "forecast_2h"), (4, "forecast_4h"), (6, "forecast_6h"), (12, "forecast_12h")):
        assert row[column] == pytest.approx(FIXTURE["expected_forecast_pct"][str(horizon)], abs=1e-3)


def test_too_little_history_gives_no_forecast_but_still_a_decision(make_app):
    client, ctx, _ = make_app()
    assert post(client, 45).status_code == 200
    row = ctx.recorder.latest()
    assert row["forecast_2h"] is None and row["eta_below_30_h"] is None


def test_a_crashing_model_never_breaks_the_reply(make_app):
    class Broken(StubStore):
        def predict_irrigation(self, *a):
            raise RuntimeError("boom")

        def forecast(self, series):
            raise RuntimeError("boom")

    client, ctx, _ = make_app(store_override=Broken())
    seed_flat_history(ctx)
    r = post(client, 45)
    assert r.status_code == 200 and r.json() == {"pump": 0}
    assert ctx.recorder.latest()["reason"] == "no_weather_safe"


def test_a_crashing_weather_client_never_breaks_the_reply(make_app):
    class Broken:
        last_error = None

        def get(self):
            raise RuntimeError("boom")

    client, _, _ = make_app(weather=Broken())
    assert post(client, 45).json() == {"pump": 0}


# ---------------------------------------------------------------------------- outages
def test_slow_weather_api_does_not_slow_down_predict(make_app):
    def slow(request):
        time.sleep(2)
        return httpx.Response(500)

    settings = load_settings()
    from dataclasses import replace
    weather = WeatherClient(replace(settings, lat=23.8, lon=90.4),
                            client=httpx.Client(transport=httpx.MockTransport(slow)))
    client, ctx, _ = make_app(weather=weather)
    started = time.perf_counter()
    r = post(client, 45)
    assert time.perf_counter() - started < 1.0
    assert r.status_code == 200 and ctx.recorder.latest()["reason"] == "no_weather_safe"


def test_dead_weather_api_still_answers(make_app):
    def down(request):
        raise httpx.ConnectError("no route")

    from dataclasses import replace
    weather = WeatherClient(replace(load_settings(), lat=23.8, lon=90.4),
                            client=httpx.Client(transport=httpx.MockTransport(down)), background=False)
    client, _, _ = make_app(weather=weather)
    assert post(client, 45).json() == {"pump": 0}
    assert post(client, 15).json() == {"pump": 1}


def test_database_down_does_not_affect_the_api(make_app):
    db = Database("postgresql://u:p@127.0.0.1:1/db", connect_timeout=1)
    client, ctx, _ = make_app(db=db)
    started = time.perf_counter()
    assert post(client, 20).json() == {"pump": 1}
    assert post(client, 70).json() == {"pump": 0}
    assert time.perf_counter() - started < 2
    assert ctx.recorder.flush() is False                              # the writer fails, quietly
    assert client.get("/api/latest", headers=KEY).json()["moisture"] == 70
    logs = client.get("/api/logs", headers=KEY).json()
    assert logs["source"] == "memory" and logs["count"] == 2
    health = client.get("/health").json()
    assert health["status"] == "ok" and health["storage"]["state"] == "error" and health["storage"]["pending_rows"] == 2


def test_requests_and_health_never_touch_the_database(make_app, tmp_path):
    db = CountingDB(f"sqlite:///{tmp_path / 'count.db'}")
    client, _, _ = make_app(db=db)
    for m in (20, 45, 70):
        post(client, m)
    client.get("/health")
    client.get("/api/latest", headers=KEY)
    assert db.total_calls == 0


# ------------------------------------------------------------------------ fault + alert
def failed_cycle(client, clock, moisture=40):
    """One pump run that does not wet the soil, ending with the request that closes its 3-minute window."""
    for pump, wait in ((0, 30), (1, 30), (1, 30), (0, 130)):
        post(client, moisture, pump)
        clock.advance(wait)
    post(client, moisture, 0)                                          # >= 180 s after the run began
    clock.advance(30)


def good_cycle(client, clock, moisture=40):
    for pump, m, wait in ((0, moisture, 30), (1, moisture, 30), (1, moisture + 5, 30), (0, moisture + 5, 130)):
        post(client, m, pump)
        clock.advance(wait)
    post(client, moisture + 5, 0)
    clock.advance(30)


def test_three_failed_cycles_send_exactly_one_alert(make_app):
    alerts = FakeAlerts()
    client, ctx, clock = make_app(alerts=alerts, store_override=StubStore(p=0.0))
    failed_cycle(client, clock)
    failed_cycle(client, clock)
    assert alerts.sent == []
    failed_cycle(client, clock)
    assert len(alerts.sent) == 1
    subject, text = alerts.sent[0]
    assert "aquasense-1" in subject and "3 times in a row" in text
    assert ctx.recorder.latest()["fault_flag"] is True
    ctx.recorder.flush()
    stored = ctx.recorder.db.recent_rows(1000)
    assert any(r["fault_flag"] for r in stored)


def test_alert_cooldown_then_second_alert(make_app):
    alerts = FakeAlerts()
    client, _, clock = make_app(alerts=alerts, store_override=StubStore(p=0.0))
    for _ in range(3):
        failed_cycle(client, clock)
    failed_cycle(client, clock)                                        # 4th failure, inside the 6 h cooldown
    assert len(alerts.sent) == 1
    clock.advance(6 * 3600)
    failed_cycle(client, clock)
    assert len(alerts.sent) == 2


def test_a_good_cycle_resets_the_streak(make_app):
    alerts = FakeAlerts()
    client, _, clock = make_app(alerts=alerts, store_override=StubStore(p=0.0))
    failed_cycle(client, clock)
    failed_cycle(client, clock)
    good_cycle(client, clock)
    failed_cycle(client, clock)
    failed_cycle(client, clock)
    assert alerts.sent == []


def test_alert_that_could_not_be_delivered_is_retried_next_cycle(make_app):
    alerts = FakeAlerts(status="failed")
    client, ctx, clock = make_app(alerts=alerts, store_override=StubStore(p=0.0))
    for _ in range(3):
        failed_cycle(client, clock)
    assert len(alerts.sent) == 1
    assert ctx.recorder.fault_state("aquasense-1").last_alert_ts is None      # cooldown rolled back
    failed_cycle(client, clock)
    assert len(alerts.sent) == 2


def test_delivered_alert_keeps_the_cooldown_and_is_logged(make_app):
    alerts = FakeAlerts(status="sent")
    client, ctx, clock = make_app(alerts=alerts, store_override=StubStore(p=0.0))
    for _ in range(3):
        failed_cycle(client, clock)
    assert ctx.recorder.fault_state("aquasense-1").last_alert_ts is not None
    ctx.recorder.flush()
    with ctx.recorder.db.engine.connect() as conn:
        from sqlalchemy import text
        rows = conn.execute(text("select kind, status, device from alerts")).all()
    assert [tuple(r) for r in rows] == [("pump_no_effect", "sent", "aquasense-1")]


def test_each_device_has_its_own_fault_state(make_app):
    alerts = FakeAlerts()
    client, ctx, clock = make_app(alerts=alerts, store_override=StubStore(p=0.0))
    for _ in range(2):
        failed_cycle(client, clock)
    post(client, 40, 0, device="other")
    assert ctx.recorder.fault_state("other").consecutive_failures == 0
    assert ctx.recorder.fault_state("aquasense-1").consecutive_failures == 2


# ---------------------------------------------------------------------------- storage
def test_a_flush_stores_every_column_and_the_fault_state(make_app):
    client, ctx, clock = make_app(store_override=StubStore(p=0.9))
    post(client, 45, 0)
    clock.advance(30)
    post(client, 46, 1)
    assert ctx.recorder.flush() is True
    rows = ctx.recorder.db.recent_rows(10)
    assert [r["moisture"] for r in rows] == [46.0, 45.0]
    assert set(rows[0]) == set(READING_COLUMNS)
    assert rows[0]["pump_reported"] == 1 and rows[0]["pump_decision"] == 1 and rows[0]["reason"] == "model1"
    assert rows[0]["model_versions"] == "stub" and rows[0]["ts_utc"] == T0 + timedelta(seconds=30)
    assert ctx.recorder.db.load_fault_states()["aquasense-1"].last_pump == 1


def test_memory_only_mode_works(make_app):
    client, _, _ = make_app(db=None)
    post(client, 45)
    body = client.get("/api/logs", headers=KEY).json()
    assert body["source"] == "memory" and body["count"] == 1
    assert client.get("/health").json()["storage"]["mode"] == "memory-only"


# ------------------------------------------------------------------------ read endpoints
def test_latest(make_app):
    client, _, clock = make_app()
    assert client.get("/api/latest", headers=KEY).status_code == 404
    post(client, 40)
    clock.advance(75)
    post(client, 41, device="other")
    clock.advance(10)
    body = client.get("/api/latest", headers=KEY).json()
    assert body["device"] == "other" and body["moisture"] == 41.0 and body["age_seconds"] == pytest.approx(10.0)
    one = client.get("/api/latest", params={"device": "aquasense-1"}, headers=KEY).json()
    assert one["moisture"] == 40.0 and one["age_seconds"] == pytest.approx(85.0)
    assert client.get("/api/latest", params={"device": "nope"}, headers=KEY).status_code == 404


def test_latest_after_a_restart_is_read_from_the_database(make_app, tmp_path):
    client, ctx, _ = make_app()
    post(client, 40)
    ctx.recorder.flush()
    client2, _, _ = make_app()                                         # same sqlite file, empty memory
    assert client2.get("/api/latest", headers=KEY).json()["moisture"] == 40.0


def test_logs_limit_device_and_order(make_app):
    client, ctx, clock = make_app()
    for i in range(5):
        post(client, 40 + i)
        clock.advance(30)
    post(client, 11, device="other")
    body = client.get("/api/logs", params={"limit": 3}, headers=KEY).json()
    assert body["count"] == 3 and body["rows"][0]["device"] == "other"
    only = client.get("/api/logs", params={"device": "aquasense-1", "limit": 100}, headers=KEY).json()
    assert [r["moisture"] for r in only["rows"]] == [44.0, 43.0, 42.0, 41.0, 40.0]
    assert isinstance(only["rows"][0]["ts_utc"], str)
    for bad in (0, 1001, "x"):
        assert client.get("/api/logs", params={"limit": bad}, headers=KEY).status_code == 422


def test_export_csv_has_stored_and_pending_rows(make_app):
    client, ctx, clock = make_app(store_override=StubStore(p=0.0))
    post(client, 45)
    ctx.recorder.flush()
    clock.advance(30)
    post(client, 55)
    r = client.get("/api/export.csv", headers=KEY)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "aquasense_readings.csv" in r.headers["content-disposition"]
    table = list(csv.reader(io.StringIO(r.text)))
    assert table[0] == READING_COLUMNS and len(table) == 3
    first = dict(zip(table[0], table[1]))
    assert first["moisture"] == "45.0" and first["reason"] == "model1" and first["forecast_2h"] == ""


# ------------------------------------------------------------------------------- CORS
def test_cors_allows_only_the_configured_website(make_app):
    site = "https://farm.example.com"
    client, _, _ = make_app(allowed_origins=(site,))
    post(client, 40)
    ok = client.get("/api/latest", headers={**KEY, "Origin": site})
    assert ok.headers["access-control-allow-origin"] == site
    other = client.get("/api/latest", headers={**KEY, "Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in other.headers
    pre = client.options("/api/latest", headers={"Origin": site, "Access-Control-Request-Method": "GET",
                                                 "Access-Control-Request-Headers": "x-api-key"})
    assert pre.status_code == 200 and pre.headers["access-control-allow-origin"] == site
    assert "x-api-key" in pre.headers["access-control-allow-headers"].lower()


def test_no_cors_headers_without_configuration(make_app):
    client, _, _ = make_app()
    r = client.get("/health", headers={"Origin": "https://farm.example.com"})
    assert "access-control-allow-origin" not in r.headers


# ---------------------------------------------------------------------------- lifespan
def test_shutdown_flushes_what_is_pending(make_app):
    client, ctx, _ = make_app(flush_seconds=3600)
    with client:                                                        # runs startup and shutdown
        post(client, 45)
        assert ctx.recorder.pending_rows() == 1                         # waiting in memory, not written yet
    assert ctx.recorder.pending_rows() == 0
    assert len(ctx.recorder.db.recent_rows(10)) == 1

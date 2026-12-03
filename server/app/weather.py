"""Weather from Open-Meteo: current temperature / humidity and rain probability.

Weather data by Open-Meteo.com  (https://open-meteo.com/, licence CC BY 4.0).
The free API is for NON-COMMERCIAL use only; see docs/DATA_LICENSES.md.

Design goals
------------
* ``/predict`` must never wait for the weather API. ``WeatherClient.get()`` only
  reads the cache and, when the cache is missing or older than the cache time
  (default 10 min), starts ONE background refresh. The ESP32 waits at most 5 s
  while the pump is ON, so a slow weather API must not be able to block it.
* HTTP timeout 5 s. On failure the old cache is reused (flagged ``stale``) and the
  next attempt waits ``RETRY_AFTER_FAILURE_S`` so a dead API is not hammered.
* A cache older than ``MAX_STALE_S`` (3 h) is dropped: a rain forecast that old is
  worse than none (the rules then fall back to the safe default).

"Rain probability" = max ``precipitation_probability`` over the next 3 hours.
Open-Meteo reports it for the PRECEDING hour of each timestamp, so the hourly
stamps that cover the next three hours are those with  now < stamp <= now + 3 h.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

import httpx

from .config import Settings

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
ATTRIBUTION = "Weather data by Open-Meteo.com"
ATTRIBUTION_URL = "https://open-meteo.com/"
RAIN_WINDOW_HOURS = 3
RETRY_AFTER_FAILURE_S = 60.0
MAX_STALE_S = 3 * 3600.0


@dataclass(frozen=True)
class Weather:
    temperature: float | None     # degrees C, 2 m
    humidity: float | None        # relative humidity, %
    rain_prob: float | None       # max probability over the next 3 h, %
    observed_at: str | None       # Open-Meteo local time of the "current" values
    stale: bool = False           # True when served from an expired cache

    @property
    def has_model_inputs(self) -> bool:
        return self.temperature is not None and self.humidity is not None


def _number(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_response(data: dict) -> Weather:
    """Turn an Open-Meteo JSON response into ``Weather``. Raises on a broken shape."""
    current = data["current"]
    now = datetime.fromisoformat(current["time"])          # local time (timezone param)
    temperature = _number(current.get("temperature_2m"))
    humidity = _number(current.get("relative_humidity_2m"))

    rain_prob = None
    hourly = data.get("hourly") or {}
    stamps = hourly.get("time") or []
    probs = hourly.get("precipitation_probability") or []
    end = now + timedelta(hours=RAIN_WINDOW_HOURS)
    window = [
        p for stamp, raw in zip(stamps, probs)
        if (p := _number(raw)) is not None and now < datetime.fromisoformat(stamp) <= end
    ]
    if window:
        rain_prob = max(window)
    return Weather(temperature, humidity, rain_prob, current["time"])


class WeatherClient:
    def __init__(
        self,
        settings: Settings,
        client: httpx.Client | None = None,
        clock=time.monotonic,
        background: bool = True,
    ):
        self._s = settings
        self._client = client or httpx.Client(timeout=settings.weather_timeout_seconds)
        self._clock = clock
        self._background = background
        self._lock = threading.Lock()
        self._cached: Weather | None = None
        self._cached_at: float | None = None
        self._next_try_at = 0.0
        self._refreshing = False
        self.last_error: str | None = None

    # ------------------------------------------------------------------ public
    def get(self) -> Weather | None:
        """Cached weather or None. Never blocks on the network when background=True."""
        if not self._s.weather_enabled:
            return None
        start = False
        with self._lock:
            now = self._clock()
            expired = (
                self._cached is None
                or now - self._cached_at >= self._s.weather_cache_seconds
            )
            if expired and not self._refreshing and now >= self._next_try_at:
                self._refreshing = True
                start = True
        if start:
            if self._background:
                threading.Thread(target=self._refresh, daemon=True, name="weather-refresh").start()
            else:
                self._refresh()
        with self._lock:
            if self._cached is None:
                return None
            age = self._clock() - self._cached_at
            if age > MAX_STALE_S:
                return None
            return replace(self._cached, stale=age >= self._s.weather_cache_seconds)

    # ----------------------------------------------------------------- private
    def _fetch(self) -> Weather:
        params = {
            "latitude": self._s.lat,
            "longitude": self._s.lon,
            "current": "temperature_2m,relative_humidity_2m",
            "hourly": "precipitation_probability",
            "timezone": self._s.timezone,
            "forecast_days": 2,
        }
        response = self._client.get(
            OPEN_METEO_URL, params=params, timeout=self._s.weather_timeout_seconds
        )
        response.raise_for_status()
        return parse_response(response.json())

    def _refresh(self) -> None:
        try:
            weather = self._fetch()
        except Exception as exc:   # network, HTTP status, bad JSON, bad shape: same handling
            with self._lock:
                self.last_error = f"{type(exc).__name__}: {exc}"
                self._next_try_at = self._clock() + RETRY_AFTER_FAILURE_S
                self._refreshing = False
            return
        with self._lock:
            self._cached = weather
            self._cached_at = self._clock()
            self._next_try_at = 0.0
            self.last_error = None
            self._refreshing = False

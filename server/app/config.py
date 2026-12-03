"""Runtime configuration, read from environment variables (see .env.example).

Nothing secret has a default value. The on-device moisture limits (30 % / 60 %)
are NOT configurable here on purpose: they live in the firmware and in
``app/rules.py`` as constants, and the server must never bypass them.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


def _text(name: str) -> str | None:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return None
    return value.strip()


def _number(name: str, default: float, cast=float):
    raw = _text(name)
    if raw is None:
        return default
    try:
        return cast(raw)
    except ValueError as exc:
        raise ValueError(f"Environment variable {name}={raw!r} is not a valid number") from exc


@dataclass(frozen=True)
class Settings:
    # security
    device_api_key: str | None
    admin_token: str | None      # website login + manual pump control (never the device key)
    # storage
    database_url: str
    # weather
    lat: float | None
    lon: float | None
    rain_prob_threshold: float
    weather_cache_seconds: int
    weather_timeout_seconds: float
    # fault detection
    min_rise: float
    fault_consecutive_cycles: int
    fault_window_seconds: int
    alert_cooldown_hours: float
    # email
    email_provider: str
    email_api_key: str | None
    alert_to_email: str | None
    alert_from: str | None
    # storage behaviour
    db_flush_seconds: int        # 0 = write every reading right away (still off the request path)
    retention_days: int          # readings older than this are deleted
    # website
    allowed_origins: tuple[str, ...]
    manual_max_minutes: int
    timezone: str = "Asia/Dhaka"

    @property
    def weather_enabled(self) -> bool:
        return self.lat is not None and self.lon is not None


def load_settings() -> Settings:
    origins = _text("ALLOWED_ORIGINS") or ""
    database_url = _text("DATABASE_URL") or "sqlite:///./dev.db"
    # Neon Free suspends its compute after 5 idle minutes and gives 100 CU-hours/month, so a
    # remote database is written in batches (default 20 min). A local SQLite file is written at once.
    default_flush = 0 if database_url.startswith("sqlite") else 1200
    return Settings(
        device_api_key=_text("DEVICE_API_KEY"),
        admin_token=_text("ADMIN_TOKEN"),
        database_url=database_url,
        lat=_number("LAT", None) if _text("LAT") else None,
        lon=_number("LON", None) if _text("LON") else None,
        rain_prob_threshold=_number("RAIN_PROB_THRESHOLD", 60.0),
        weather_cache_seconds=_number("WEATHER_CACHE_SECONDS", 600, int),
        weather_timeout_seconds=_number("WEATHER_TIMEOUT_SECONDS", 5.0),
        min_rise=_number("MIN_RISE", 2.0),
        fault_consecutive_cycles=_number("FAULT_CONSECUTIVE_CYCLES", 3, int),
        fault_window_seconds=_number("FAULT_WINDOW_SECONDS", 180, int),
        alert_cooldown_hours=_number("ALERT_COOLDOWN_HOURS", 6.0),
        email_provider=(_text("EMAIL_PROVIDER") or "resend").lower(),
        email_api_key=_text("EMAIL_API_KEY"),
        alert_to_email=_text("ALERT_TO_EMAIL"),
        alert_from=_text("ALERT_FROM"),
        db_flush_seconds=_number("DB_FLUSH_SECONDS", default_flush, int),
        retention_days=_number("RETENTION_DAYS", 180, int),
        allowed_origins=tuple(o.strip() for o in origins.split(",") if o.strip()),
        manual_max_minutes=_number("MANUAL_MAX_MINUTES", 30, int),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Settings are read once per process. Tests call ``load_settings()`` directly."""
    return load_settings()

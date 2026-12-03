"""Shared test doubles: a controllable clock, fake weather / e-mail, a counting database."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.alerts import AlertOutcome
from app.db import READING_COLUMNS, Database
from app.weather import Weather

UTC = timezone.utc
T0 = datetime(2026, 11, 11, 6, 0, tzinfo=UTC)
KEY = {"X-API-Key": "test-key"}


class Clock:
    def __init__(self, now: datetime = T0):
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class FakeWeather:
    """Stands in for WeatherClient. ``weather=None`` means 'no weather data at all'."""

    def __init__(self, weather: Weather | None = Weather(30.0, 60.0, 10.0, "2026-11-11T12:00")):
        self.weather = weather
        self.last_error = None
        self.calls = 0

    def get(self):
        self.calls += 1
        return self.weather


class FakeAlerts:
    """Records alerts and 'delivers' them synchronously with a chosen outcome."""

    def __init__(self, status: str = "sent"):
        self.status = status
        self.sent: list[tuple[str, str]] = []

    def send_async(self, subject, text, on_done=None):
        self.sent.append((subject, text))
        if on_done:
            on_done(AlertOutcome(self.status, "fake"))


class CountingDB(Database):
    """A real (SQLite) Database that counts every call, to prove who touches the database."""

    def __init__(self, url: str):
        super().__init__(url)
        self.calls: dict[str, int] = {}

    def _count(self, name: str) -> None:
        self.calls[name] = self.calls.get(name, 0) + 1

    @property
    def total_calls(self) -> int:
        return sum(self.calls.values())

    def init(self):
        self._count("init"); return super().init()

    def write_batch(self, rows, alert_rows, fault_states):
        self._count("write_batch"); return super().write_batch(rows, alert_rows, fault_states)

    def purge_older_than(self, cutoff):
        self._count("purge"); return super().purge_older_than(cutoff)

    def load_recent_readings(self, since):
        self._count("load_recent"); return super().load_recent_readings(since)

    def load_fault_states(self):
        self._count("load_states"); return super().load_fault_states()

    def recent_rows(self, limit, device=None):
        self._count("recent_rows"); return super().recent_rows(limit, device)

    def iter_rows(self, chunk=5000):
        self._count("iter_rows"); return super().iter_rows(chunk)


class FlakyDB(CountingDB):
    """Fails the first ``failures`` writes, then works."""

    def __init__(self, url: str, failures: int = 1):
        super().__init__(url)
        self.failures = failures

    def write_batch(self, rows, alert_rows, fault_states):
        if self.failures > 0:
            self.failures -= 1
            self._count("write_failed")
            raise RuntimeError("database is down")
        return super().write_batch(rows, alert_rows, fault_states)


def make_row(ts: datetime, device: str = "aquasense-1", moisture: float = 40.0, **extra) -> dict:
    row = {c: None for c in READING_COLUMNS}
    row.update(ts_utc=ts, device=device, moisture=moisture, pump_reported=0, pump_decision=0,
               reason="no_weather_safe", fault_flag=False, model_versions="test")
    row.update(extra)
    return row

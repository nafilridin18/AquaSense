from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.config import load_settings
from app.db import Database, Recorder
from app.main import build_context, create_app
from app.models import ModelStore
from helpers import Clock, FakeAlerts, FakeWeather


@pytest.fixture(scope="session")
def store() -> ModelStore:
    """Load the real models once for the whole test session."""
    s = ModelStore()
    s.load()
    return s


@pytest.fixture
def make_app(store, tmp_path):
    """Build an app with fakes. ``db``: 'sqlite' (file in tmp_path), None (memory only) or a Database."""

    def _make(weather="default", alerts=None, db="sqlite", flush_seconds=1200, clock=None,
              store_override=None, **settings_overrides):
        values = dict(device_api_key="test-key", lat=23.8, lon=90.4)
        values.update(settings_overrides)
        settings = replace(load_settings(), **values)
        clock = clock or Clock()
        if db == "sqlite":
            db = Database(f"sqlite:///{tmp_path / 'test.db'}")
        recorder = Recorder(db, flush_seconds=flush_seconds, clock=clock)
        ctx = build_context(
            settings,
            store=store_override or store,
            weather=FakeWeather() if weather == "default" else weather,
            recorder=recorder,
            alerts=alerts or FakeAlerts(),
            clock=clock,
        )
        return TestClient(create_app(ctx)), ctx, clock

    return _make

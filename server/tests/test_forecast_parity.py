"""Model 2: MANDATORY parity test + history requirements.

The server's feature + predict code run on parity_fixture.json "hourly_pct" must
reproduce "expected_forecast_pct" (absolute difference < 1e-3).
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

FIXTURE = json.loads(
    (Path(__file__).resolve().parent.parent / "models" / "forecast" / "parity_fixture.json").read_text(encoding="utf-8")
)


def fixture_series(tz=None) -> pd.Series:
    values = FIXTURE["hourly_pct"]
    idx = pd.date_range(pd.Timestamp(FIXTURE["start_local"]), periods=len(values), freq="1h", tz=tz)
    return pd.Series(values, index=idx, dtype="float64")


def test_parity_with_training_fixture(store):
    out = store.forecast(fixture_series())
    assert out is not None
    assert set(out) == {2, 4, 6, 12, 24}
    for h, expected in FIXTURE["expected_forecast_pct"].items():
        assert abs(out[int(h)] - expected) < 1e-3, f"horizon {h}h differs"


def test_only_last_25_hours_matter(store):
    full = store.forecast(fixture_series())
    tail = store.forecast(fixture_series().iloc[-25:])
    assert full == tail


def test_old_missing_value_is_ignored(store):
    s = fixture_series()
    s.iloc[0] = np.nan                      # older than 25 h: irrelevant
    assert store.forecast(s) is not None


def test_timezone_aware_asia_dhaka_index_gives_same_result(store):
    assert store.forecast(fixture_series(tz="Asia/Dhaka")) == store.forecast(fixture_series())


def test_forecast_is_clipped_to_0_100(store):
    s = fixture_series()
    s.iloc[-24:] = 0.0                      # bone dry
    out = store.forecast(s)
    assert out is not None and all(0.0 <= v <= 100.0 for v in out.values())


def test_24_values_is_insufficient(store):
    assert store.forecast(fixture_series().iloc[-24:]) is None


def test_gap_inside_last_25_hours_is_insufficient(store):
    s = fixture_series()
    s = s.drop(s.index[-10])                # an hour missing -> not consecutive
    assert len(s) >= 25
    assert store.forecast(s) is None


def test_nan_inside_last_25_hours_is_insufficient(store):
    s = fixture_series()
    s.iloc[-3] = np.nan
    assert store.forecast(s) is None


def test_non_datetime_index_is_rejected(store):
    s = pd.Series(np.linspace(40, 60, 30))
    assert store.forecast(s) is None

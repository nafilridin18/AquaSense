"""Hourly aggregation, gap filling, 25-hour rule, ETA and the end-to-end forecast pipeline."""
import json
from pathlib import Path

import pandas as pd
import pytest

from app.hourly import (
    INSUFFICIENT, OK, build_hourly_series, compute_forecast, eta_below_threshold,
    fill_small_gaps, hourly_means,
)

FIXTURE = json.loads(
    (Path(__file__).resolve().parent.parent / "models" / "forecast" / "parity_fixture.json").read_text(encoding="utf-8")
)
LAST_HOUR = pd.Timestamp("2026-11-11 14:00", tz="Asia/Dhaka")
NOW = (LAST_HOUR + pd.Timedelta(minutes=45)).tz_convert("UTC").to_pydatetime()


def readings_for(values, last_hour=LAST_HOUR):
    """One value per local clock hour (oldest first, ending at last_hour); None = no readings that hour.
    Two readings per hour (at :10 and :40), like a device that reports regularly."""
    out, n = [], len(values)
    for i, v in enumerate(values):
        if v is None:
            continue
        hour = last_hour - pd.Timedelta(hours=n - 1 - i)
        for minute in (10, 40):
            out.append(((hour + pd.Timedelta(minutes=minute)).tz_convert("UTC").to_pydatetime(), v))
    return out


class FakeStore:
    def __init__(self):
        self.series = None

    def forecast(self, series):
        self.series = series
        return {2: 50.0, 4: 45.0, 6: 40.0, 12: 25.0, 24: 20.0}


# --------------------------------------------------------------- aggregation
def test_hourly_means_use_asia_dhaka_clock_hours():
    # 18:10Z and 18:40Z are 00:10 and 00:40 the NEXT day in Dhaka (UTC+6)
    series = hourly_means([
        (pd.Timestamp("2026-11-11 18:10", tz="UTC").to_pydatetime(), 40.0),
        (pd.Timestamp("2026-11-11 18:40", tz="UTC").to_pydatetime(), 50.0),
        (pd.Timestamp("2026-11-11 19:05", tz="UTC").to_pydatetime(), 60.0),
    ])
    assert list(series.index) == [pd.Timestamp("2026-11-12 00:00", tz="Asia/Dhaka"),
                                  pd.Timestamp("2026-11-12 01:00", tz="Asia/Dhaka")]
    assert list(series.values) == [45.0, 60.0]


def test_empty_input():
    assert hourly_means([]).empty
    assert build_hourly_series([], NOW) is None


def test_series_is_25_complete_dhaka_hours_ending_now():
    s = build_hourly_series(readings_for([50.0] * 48), NOW)
    assert len(s) == 25 and str(s.index.tz) == "Asia/Dhaka"
    assert s.index[-1] == LAST_HOUR and s.index[0] == LAST_HOUR - pd.Timedelta(hours=24)
    assert s.notna().all()


def test_current_partial_hour_is_included():
    values = [50.0] * 48
    readings = readings_for(values)[:-2]                       # drop the current hour's two readings...
    readings.append((NOW - pd.Timedelta(minutes=40), 61.0))    # ...and add a single reading in it
    s = build_hourly_series(readings, NOW)
    assert s is not None and s.iloc[-1] == 61.0


def test_naive_now_is_rejected():
    with pytest.raises(ValueError):
        build_hourly_series(readings_for([50.0] * 48), NOW.replace(tzinfo=None))


# ---------------------------------------------------------------- gap filling
def test_gaps_up_to_two_hours_are_interpolated():
    values = [50.0] * 48
    values[-10], values[-9] = None, None                       # a 2-hour gap
    values[-11], values[-8] = 40.0, 49.0                       # neighbours: 40 ... 49
    s = build_hourly_series(readings_for(values), NOW)
    assert s is not None
    assert s.iloc[-10] == pytest.approx(43.0) and s.iloc[-9] == pytest.approx(46.0)


def test_one_hour_gap_is_interpolated_linearly():
    values = [50.0] * 48
    values[-12], values[-11], values[-10] = 40.0, None, 44.0
    s = build_hourly_series(readings_for(values), NOW)
    assert s.iloc[-11] == pytest.approx(42.0)


def test_three_hour_gap_is_not_filled_so_forecast_is_unavailable():
    values = [50.0] * 48
    values[-10] = values[-9] = values[-8] = None
    assert build_hourly_series(readings_for(values), NOW) is None


def test_fill_small_gaps_leaves_long_gaps_and_ends_untouched():
    idx = pd.date_range("2026-11-11 00:00", periods=10, freq="1h", tz="Asia/Dhaka")
    s = pd.Series([1.0, None, None, None, 5.0, 6.0, None, 8.0, 9.0, 10.0], index=idx).dropna()
    out = fill_small_gaps(s)
    assert out.iloc[1:4].isna().all()                          # 3-hour gap stays empty
    assert out.iloc[6] == pytest.approx(7.0)                   # 1-hour gap filled


def test_missing_current_hour_means_insufficient():
    values = [50.0] * 47 + [None]                              # nothing yet in the current hour
    assert build_hourly_series(readings_for(values), NOW) is None


def test_missing_recent_hour_cannot_be_extrapolated():
    values = [50.0] * 46 + [None, 50.0]                        # hour before current is fine (inner gap)
    assert build_hourly_series(readings_for(values), NOW) is not None
    values = [50.0] * 47 + [None]
    assert build_hourly_series(readings_for(values), NOW) is None


def test_only_24_hours_of_history_is_insufficient():
    assert build_hourly_series(readings_for([50.0] * 24), NOW) is None
    assert build_hourly_series(readings_for([50.0] * 25), NOW) is not None


# ------------------------------------------------------------------------ ETA
def test_eta_linear_interpolation_between_points():
    f = {2: 50.0, 4: 45.0, 6: 40.0, 12: 25.0}
    assert eta_below_threshold(55.0, f) == pytest.approx(10.0)          # 6 + (40-30)/(40-25)*6
    assert eta_below_threshold(40.0, {2: 36.0, 4: 32.0, 6: 28.0, 12: 20.0}) == pytest.approx(5.0)


def test_eta_none_when_no_crossing_within_12_hours():
    assert eta_below_threshold(55.0, {2: 54.0, 4: 53.0, 6: 52.0, 12: 50.0}) is None
    assert eta_below_threshold(55.0, {2: 60.0, 4: 65.0, 6: 70.0, 12: 80.0}) is None


def test_eta_zero_when_already_at_or_below_threshold():
    assert eta_below_threshold(30.0, {2: 25.0}) == 0.0
    assert eta_below_threshold(12.0, {2: 50.0}) == 0.0


def test_eta_first_crossing_is_used():
    # dips below 30 between 2 h and 4 h, then recovers (rain): first crossing wins
    assert eta_below_threshold(40.0, {2: 32.0, 4: 28.0, 6: 50.0, 12: 60.0}) == pytest.approx(3.0)


# ------------------------------------------------------------ compute_forecast
def test_compute_forecast_with_fake_store():
    store = FakeStore()
    values = [55.0] * 48
    result = compute_forecast(store, readings_for(values), NOW)
    assert result.status == OK
    assert result.at(2) == 50.0 and result.at(12) == 25.0
    assert result.eta_below_30_h == pytest.approx(10.0)
    assert len(store.series) == 25


def test_compute_forecast_insufficient_history():
    store = FakeStore()
    result = compute_forecast(store, readings_for([55.0] * 10), NOW)
    assert result.status == INSUFFICIENT == "insufficient_history"
    assert result.values is None and result.eta_below_30_h is None and result.at(2) is None
    assert store.series is None                                   # the model is not even called


def test_end_to_end_pipeline_reproduces_the_training_fixture(store):
    """readings -> Dhaka hourly means -> 25 h window -> Model 2 == parity_fixture expected values."""
    start = pd.Timestamp(FIXTURE["start_local"]).tz_localize("Asia/Dhaka")
    values = FIXTURE["hourly_pct"]
    last_hour = start + pd.Timedelta(hours=len(values) - 1)
    now = (last_hour + pd.Timedelta(minutes=45)).tz_convert("UTC").to_pydatetime()
    result = compute_forecast(store, readings_for(values, last_hour), now)
    assert result.status == OK
    for h, expected in FIXTURE["expected_forecast_pct"].items():
        assert abs(result.values[int(h)] - expected) < 1e-3

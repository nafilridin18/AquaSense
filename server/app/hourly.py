"""Hourly history and the moisture forecast built from it.

Aggregation choice (and how it differs from the training data)
---------------------------------------------------------------
Stored readings (one every ~30 s) are averaged into clock-hour buckets in the
Asia/Dhaka time zone. The bucket of the CURRENT hour is included: it is the mean
of the readings seen so far in that hour, so the newest value is always fresh.

Model 2 was trained on hourly values from US field sensors (WSU network), scaled
per location with percentiles. Differences to be aware of:

* training values are hourly sensor values; here they are means of ~120 readings,
  and the latest bucket is a PARTIAL hour mean;
* the percentage scale here is the ESP32's own dry/wet calibration, not the
  per-location percentile scaling used in training;
* ``hour_sin`` / ``hour_cos`` use the local (Dhaka) clock hour, as the model was
  trained with local clock hours.

None of this has been validated on the ESP32 sensor yet (see docs/MODEL_CARDS.md).

Rules
-----
* gaps of up to 2 missing hours INSIDE the data are filled by linear interpolation;
  longer gaps stay empty; nothing is extrapolated at either end;
* the forecast needs the last 25 clock hours (current hour included) to be complete,
  otherwise it is None with reason ``insufficient_history``.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Optional

import pandas as pd

TZ = "Asia/Dhaka"
MIN_HISTORY_HOURS = 25
MAX_GAP_HOURS = 2
LOOKBACK_HOURS = 48          # how much history the caller should load from the DB
ETA_THRESHOLD = 30.0         # the on-device "dry" limit
ETA_HORIZONS = (2, 4, 6, 12)

OK = "ok"
INSUFFICIENT = "insufficient_history"


def hourly_means(readings: Iterable[tuple[datetime, float]]) -> pd.Series:
    """Mean moisture per Asia/Dhaka clock hour. ``readings``: (aware UTC datetime, %)."""
    pairs = list(readings)
    if not pairs:
        return pd.Series(dtype="float64", index=pd.DatetimeIndex([], tz=TZ))
    index = pd.to_datetime([ts for ts, _ in pairs], utc=True).tz_convert(TZ)
    series = pd.Series([float(v) for _, v in pairs], index=index)
    return series.groupby(series.index.floor("h")).mean()


def fill_small_gaps(series: pd.Series, max_gap: int = MAX_GAP_HOURS) -> pd.Series:
    """Regular hourly grid; fill inner gaps of <= max_gap hours by linear interpolation."""
    if series.empty:
        return series
    grid = pd.date_range(series.index.min(), series.index.max(), freq="1h")
    full = series.reindex(grid)
    missing = full.isna().to_numpy()
    interpolated = full.interpolate(method="linear", limit_area="inside")
    out = full.copy()
    i, n = 0, len(full)
    while i < n:
        if not missing[i]:
            i += 1
            continue
        j = i
        while j < n and missing[j]:
            j += 1
        if j - i <= max_gap and i > 0 and j < n:        # inner gap, short enough
            out.iloc[i:j] = interpolated.iloc[i:j]
        i = j
    return out


def build_hourly_series(
    readings: Iterable[tuple[datetime, float]], now: datetime
) -> Optional[pd.Series]:
    """The last 25 clock hours ending with the current hour, or None if incomplete."""
    now_local = pd.Timestamp(now)
    if now_local.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    now_local = now_local.tz_convert(TZ)
    current_hour = now_local.floor("h")
    oldest = current_hour - pd.Timedelta(hours=LOOKBACK_HOURS - 1)

    kept = [(ts, v) for ts, v in readings if oldest <= pd.Timestamp(ts).tz_convert(TZ) <= now_local]
    filled = fill_small_gaps(hourly_means(kept))
    if filled.empty:
        return None
    window = pd.date_range(current_hour - pd.Timedelta(hours=MIN_HISTORY_HOURS - 1), current_hour, freq="1h")
    series = filled.reindex(window)
    if series.isna().any():
        return None
    return series


def eta_below_threshold(
    current: float, forecast: dict[int, float], threshold: float = ETA_THRESHOLD
) -> Optional[float]:
    """Hours until moisture first crosses ``threshold`` downwards (linear interpolation
    over now, +2, +4, +6, +12 h). 0.0 if already at/below it, None if no crossing in 12 h."""
    if current <= threshold:
        return 0.0
    points = [(0.0, float(current))] + [(float(h), forecast[h]) for h in ETA_HORIZONS if h in forecast]
    for (t0, a), (t1, b) in zip(points, points[1:]):
        if a > threshold and b <= threshold:
            return t0 + (a - threshold) / (a - b) * (t1 - t0)
    return None


@dataclass(frozen=True)
class ForecastResult:
    status: str                              # "ok" or "insufficient_history"
    values: Optional[dict[int, float]]       # horizon (h) -> moisture %, None if no forecast
    eta_below_30_h: Optional[float]

    def at(self, hours: int) -> Optional[float]:
        return None if self.values is None else self.values.get(hours)


def compute_forecast(store, readings: Iterable[tuple[datetime, float]], now: datetime) -> ForecastResult:
    """Hourly history -> Model 2 forecast + ETA. ``store`` needs a ``forecast(series)`` method."""
    series = build_hourly_series(readings, now)
    if series is None:
        return ForecastResult(INSUFFICIENT, None, None)
    values = store.forecast(series)
    if values is None:
        return ForecastResult(INSUFFICIENT, None, None)
    return ForecastResult(OK, values, eta_below_threshold(float(series.iloc[-1]), values))

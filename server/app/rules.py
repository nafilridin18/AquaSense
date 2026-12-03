"""Irrigation decision rules: pure functions, no I/O, no model calls.

The ESP32 firmware already enforces two hard limits on its own and the server
must NEVER bypass them:

* moisture < 30 %  -> pump always ON
* moisture >= 60 % -> pump always OFF   (firmware: ``moisture >= WET_PERCENT``)
* 30 % <= moisture < 60 % -> the server decides (the "mid band")

Inside the mid band the order of rules is fixed (first match wins):

1. rain expected (rain probability >= threshold)      -> OFF  "rain_expected"
2. 2-hour forecast says moisture will drop below 30 % -> ON   "forecast_dry"
3. Model 1 (needs temperature + humidity)             -> ON/OFF "model1"
4. nothing usable (no weather data at all)            -> OFF  "no_weather_safe"

Note on the 60 % boundary: the task text says "> 60 %", but the firmware turns
the pump off at ``>= 60``. The server follows the firmware so that it never
reports a decision the device would ignore.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

HARD_LOW = 30.0    # below this: always ON (on-device rule)
HARD_HIGH = 60.0   # at or above this: always OFF (on-device rule)
MODEL1_THRESHOLD = 0.5

REASONS = (
    "hard_low",
    "hard_high",
    "rain_expected",
    "forecast_dry",
    "model1",
    "no_weather_safe",
)


@dataclass(frozen=True)
class Decision:
    pump: int      # 1 = ON, 0 = OFF
    reason: str    # one of REASONS


def _clean(value: Optional[float]) -> Optional[float]:
    """Treat None and NaN the same way: 'not available'."""
    if value is None:
        return None
    value = float(value)
    return None if math.isnan(value) else value


def decide(
    moisture: float,
    rain_prob: Optional[float] = None,
    forecast_2h: Optional[float] = None,
    p_irrigate: Optional[float] = None,
    rain_prob_threshold: float = 60.0,
) -> Decision:
    """Return the pump decision and the reason for it.

    ``p_irrigate`` is Model 1's probability of "irrigate". The caller computes it
    only when temperature and humidity are available, otherwise passes None.
    """
    if moisture is None or math.isnan(float(moisture)):
        raise ValueError("moisture must be a number")

    # 1-2: on-device hard rules always win, whatever the weather or the models say
    if moisture < HARD_LOW:
        return Decision(1, "hard_low")
    if moisture >= HARD_HIGH:
        return Decision(0, "hard_high")

    # mid band
    rain_prob = _clean(rain_prob)
    forecast_2h = _clean(forecast_2h)
    p_irrigate = _clean(p_irrigate)

    if rain_prob is not None and rain_prob >= rain_prob_threshold:
        return Decision(0, "rain_expected")
    if forecast_2h is not None and forecast_2h < HARD_LOW:
        return Decision(1, "forecast_dry")
    if p_irrigate is not None:
        return Decision(1 if p_irrigate >= MODEL1_THRESHOLD else 0, "model1")
    return Decision(0, "no_weather_safe")

"""Pump fault detection: "pump ran but the soil did not get wetter".

A *pump run* = consecutive requests that report ``pump=1``. For each run we compare

* the moisture BEFORE the run (the previous request, if it is recent), with
* the highest moisture seen within ``window_seconds`` (default 180 s) after the run starts.

A rise below ``min_rise`` points (default 2) is a *failed cycle*. The firmware stops a
run after 60 s, so evaluation happens when the first request arrives at or after the end
of the 3-minute window (not when the pump stops).

``consecutive_cycles`` failures in a row (default 3) raise the fault flag and an
``pump_no_effect`` alert; further alerts are at least ``cooldown_hours`` apart (default 6 h).
A successful rise resets the failure counter (the alert cooldown is kept, so alerts can
never be closer than the cooldown even if the pump flaps).

The detector is a small state machine. All state lives in ``FaultState`` which converts
to/from plain JSON, so it can be stored in the database and survive a Render restart.
All thresholds are configurable (``Settings`` / environment) to be tuned with real tests.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Optional

from .config import Settings

# events returned per request
CYCLE_OK = "cycle_ok"
CYCLE_FAILED = "cycle_failed"
CYCLE_INCONCLUSIVE = "cycle_inconclusive"      # run seen, but no reading followed within the window
IGNORED = "ignored_out_of_order"

ALERT_NAME = "pump_no_effect"


@dataclass(frozen=True)
class FaultConfig:
    min_rise: float = 2.0
    consecutive_cycles: int = 3
    window_seconds: int = 180
    cooldown_hours: float = 6.0
    baseline_max_age_seconds: int = 120     # older "before" readings are not trusted

    @classmethod
    def from_settings(cls, s: Settings) -> "FaultConfig":
        return cls(
            min_rise=s.min_rise,
            consecutive_cycles=s.fault_consecutive_cycles,
            window_seconds=s.fault_window_seconds,
            cooldown_hours=s.alert_cooldown_hours,
        )


@dataclass
class FaultState:
    last_ts: Optional[datetime] = None
    last_moisture: Optional[float] = None
    last_pump: Optional[int] = None
    run_active: bool = False                 # a run is waiting for its window to end
    run_start: Optional[datetime] = None
    run_baseline: Optional[float] = None
    run_max: Optional[float] = None
    run_obs: int = 0                         # readings seen after the start request, inside the window
    consecutive_failures: int = 0
    last_alert_ts: Optional[datetime] = None

    _TIME_FIELDS = ("last_ts", "run_start", "last_alert_ts")

    def to_dict(self) -> dict:
        data = asdict(self)
        for name in self._TIME_FIELDS:
            if data[name] is not None:
                data[name] = data[name].isoformat()
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "FaultState":
        data = dict(data)
        for name in cls._TIME_FIELDS:
            if data.get(name):
                data[name] = datetime.fromisoformat(data[name])
        return cls(**data)


@dataclass(frozen=True)
class FaultResult:
    fault_flag: bool                 # True while the failure streak is >= consecutive_cycles
    alert: bool                      # True exactly when an email alert should be sent now
    event: Optional[str]             # CYCLE_OK / CYCLE_FAILED / ... or None
    rise: Optional[float]            # moisture rise of the evaluated cycle, if any
    consecutive_failures: int


class FaultDetector:
    def __init__(self, config: FaultConfig | None = None):
        self.cfg = config or FaultConfig()

    def fault_flag(self, state: FaultState) -> bool:
        return state.consecutive_failures >= self.cfg.consecutive_cycles

    def observe(self, state: FaultState, ts: datetime, moisture: float, pump: int) -> FaultResult:
        """Feed one request (time, moisture %, pump as REPORTED by the device). Mutates ``state``."""
        if ts.tzinfo is None:
            raise ValueError("ts must be timezone-aware")
        pump = 1 if pump else 0
        if state.last_ts is not None and ts <= state.last_ts:
            return FaultResult(self.fault_flag(state), False, IGNORED, None, state.consecutive_failures)

        window = timedelta(seconds=self.cfg.window_seconds)
        new_run_edge = pump == 1 and state.last_pump != 1
        event: Optional[str] = None
        rise: Optional[float] = None
        alert = False

        if state.run_active:
            if new_run_edge or ts - state.run_start >= window:
                event, rise = self._evaluate(state)
                alert = event == CYCLE_FAILED and self._alert_due(state, ts)
            else:
                state.run_max = max(state.run_max, moisture)
                state.run_obs += 1

        if not state.run_active and new_run_edge:
            recent = (
                state.last_pump == 0
                and state.last_ts is not None
                and (ts - state.last_ts).total_seconds() <= self.cfg.baseline_max_age_seconds
            )
            state.run_active = True
            state.run_start = ts
            state.run_baseline = state.last_moisture if recent else moisture
            state.run_max = moisture
            state.run_obs = 0

        state.last_ts, state.last_moisture, state.last_pump = ts, float(moisture), pump
        return FaultResult(self.fault_flag(state), alert, event, rise, state.consecutive_failures)

    # ----------------------------------------------------------------- helpers
    def _evaluate(self, state: FaultState) -> tuple[str, Optional[float]]:
        if state.run_obs == 0:
            event, rise = CYCLE_INCONCLUSIVE, None
        else:
            rise = state.run_max - state.run_baseline
            if rise < self.cfg.min_rise:
                state.consecutive_failures += 1
                event = CYCLE_FAILED
            else:
                state.consecutive_failures = 0
                event = CYCLE_OK
        state.run_active = False
        state.run_start = state.run_baseline = state.run_max = None
        state.run_obs = 0
        return event, rise

    def _alert_due(self, state: FaultState, ts: datetime) -> bool:
        if state.consecutive_failures < self.cfg.consecutive_cycles:
            return False
        cooldown = timedelta(hours=self.cfg.cooldown_hours)
        if state.last_alert_ts is not None and ts - state.last_alert_ts < cooldown:
            return False
        state.last_alert_ts = ts
        return True

"""Fault-detection simulation: the pump runs but the soil does not get wetter."""
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from app.config import load_settings
from app.faults import (
    CYCLE_FAILED, CYCLE_INCONCLUSIVE, CYCLE_OK, IGNORED, FaultConfig, FaultDetector, FaultState,
)

T0 = datetime(2026, 11, 11, 6, 0, tzinfo=timezone.utc)


def cycle(start, base, final, tail=240):
    """One watering cycle as the server sees it: a request every 30 s, pump reported ON for
    two requests (60 s, the firmware limit), moisture reaching ``final`` 90 s after the run starts."""
    out = []
    for off in range(0, tail + 1, 30):
        if off < 30:
            moisture, pump = base, 0
        else:
            moisture = base + (final - base) * min(1.0, (off - 30) / 90.0)
            pump = 1 if off in (30, 60) else 0
        out.append((start + timedelta(seconds=off), moisture, pump))
    return out


def feed(detector, state, samples):
    return [detector.observe(state, ts, m, p) for ts, m, p in samples]


def run_cycles(detector, state, specs, start=T0, spacing=300):
    """specs: [(base, final), ...] one cycle every ``spacing`` seconds; returns all results."""
    results = []
    for i, (base, final) in enumerate(specs):
        results += feed(detector, state, cycle(start + timedelta(seconds=i * spacing), base, final))
    return results


def events(results):
    return [r.event for r in results if r.event]


OK_CYCLE, BAD_CYCLE = (40.0, 47.0), (40.0, 40.5)


def test_successful_cycle_is_ok():
    det, st = FaultDetector(), FaultState()
    results = run_cycles(det, st, [OK_CYCLE])
    assert events(results) == [CYCLE_OK]
    assert st.consecutive_failures == 0 and not results[-1].fault_flag
    assert next(r.rise for r in results if r.event) == pytest.approx(7.0)


def test_cycle_without_rise_is_failed():
    det, st = FaultDetector(), FaultState()
    results = run_cycles(det, st, [BAD_CYCLE])
    assert events(results) == [CYCLE_FAILED]
    assert st.consecutive_failures == 1 and not results[-1].fault_flag
    assert not any(r.alert for r in results)


def test_third_consecutive_failure_raises_flag_and_one_alert():
    det, st = FaultDetector(), FaultState()
    results = run_cycles(det, st, [BAD_CYCLE] * 3)
    assert events(results) == [CYCLE_FAILED] * 3
    assert sum(r.alert for r in results) == 1
    alert_result = next(r for r in results if r.alert)
    assert alert_result.fault_flag and alert_result.consecutive_failures == 3
    assert results[-1].fault_flag


def test_two_failures_are_not_enough():
    det, st = FaultDetector(), FaultState()
    results = run_cycles(det, st, [BAD_CYCLE] * 2)
    assert not any(r.alert or r.fault_flag for r in results)


def test_six_hour_cooldown_between_alerts():
    det, st = FaultDetector(), FaultState()
    results = run_cycles(det, st, [BAD_CYCLE] * 4)                 # 3rd alerts, 4th is inside the cooldown
    assert sum(r.alert for r in results) == 1 and results[-1].fault_flag
    later = feed(det, st, cycle(T0 + timedelta(hours=5, minutes=50), *BAD_CYCLE))
    assert not any(r.alert for r in later)                         # 5 h 50 min after the alert: still cooling down
    later = feed(det, st, cycle(T0 + timedelta(hours=6, minutes=30), *BAD_CYCLE))
    assert sum(r.alert for r in later) == 1                        # cooldown over, fault persists: alert again


def test_successful_rise_resets_the_streak():
    det, st = FaultDetector(), FaultState()
    results = run_cycles(det, st, [BAD_CYCLE, BAD_CYCLE, OK_CYCLE, BAD_CYCLE, BAD_CYCLE])
    assert events(results) == [CYCLE_FAILED, CYCLE_FAILED, CYCLE_OK, CYCLE_FAILED, CYCLE_FAILED]
    assert not any(r.alert for r in results) and st.consecutive_failures == 2
    results = run_cycles(det, st, [OK_CYCLE], start=T0 + timedelta(hours=1))
    assert st.consecutive_failures == 0 and not results[-1].fault_flag


def test_fault_flag_clears_after_a_successful_rise():
    det, st = FaultDetector(), FaultState()
    run_cycles(det, st, [BAD_CYCLE] * 3)
    assert det.fault_flag(st)
    results = run_cycles(det, st, [OK_CYCLE], start=T0 + timedelta(hours=1))
    assert not det.fault_flag(st) and not results[-1].fault_flag


def test_pump_that_stays_on_is_evaluated_once_after_the_window():
    det, st = FaultDetector(), FaultState()
    samples = [(T0 + timedelta(seconds=s), 40.0, 1) for s in range(0, 301, 30)]
    results = feed(det, st, samples)
    assert events(results) == [CYCLE_FAILED]                       # once, at the end of the 3-minute window
    assert next(i for i, r in enumerate(results) if r.event) == 6   # the request at t = 180 s


def test_new_run_closes_the_previous_one():
    det, st = FaultDetector(), FaultState()
    samples = [
        (T0, 40.0, 0), (T0 + timedelta(seconds=30), 40.0, 1), (T0 + timedelta(seconds=60), 41.0, 1),
        (T0 + timedelta(seconds=90), 41.0, 0),
        (T0 + timedelta(seconds=120), 41.5, 1),                    # a second run starts inside the window
    ]
    results = feed(det, st, samples)
    assert results[-1].event == CYCLE_FAILED and results[-1].rise == pytest.approx(1.0)
    assert st.run_active and st.run_baseline == 41.0               # the new run has its own baseline


def test_run_without_later_readings_is_inconclusive_not_a_failure():
    det, st = FaultDetector(), FaultState()
    samples = [(T0, 40.0, 0), (T0 + timedelta(seconds=30), 40.0, 1), (T0 + timedelta(seconds=630), 40.0, 0)]
    results = feed(det, st, samples)
    assert results[-1].event == CYCLE_INCONCLUSIVE and results[-1].rise is None
    assert st.consecutive_failures == 0


def test_old_baseline_is_not_trusted():
    det, st = FaultDetector(), FaultState()
    samples = [(T0, 20.0, 0)]                                      # an old, much lower reading...
    start = T0 + timedelta(seconds=600)                            # ...10 minutes before the run
    samples += [(start, 40.0, 1), (start + timedelta(seconds=30), 40.0, 1)]
    samples += [(start + timedelta(seconds=s), 40.0, 0) for s in (60, 90, 120, 150, 180)]
    results = feed(det, st, samples)
    assert events(results) == [CYCLE_FAILED]                       # baseline is 40, not 20: no fake +20 "rise"


def test_first_ever_request_with_pump_on_starts_a_run():
    det, st = FaultDetector(), FaultState()
    feed(det, st, [(T0, 40.0, 1)])
    assert st.run_active and st.run_baseline == 40.0


def test_thresholds_are_configurable():
    cfg = FaultConfig(min_rise=5.0, consecutive_cycles=2)
    det, st = FaultDetector(cfg), FaultState()
    results = run_cycles(det, st, [(40.0, 44.0), (40.0, 44.0)])    # +4 is below 5 -> failed
    assert events(results) == [CYCLE_FAILED, CYCLE_FAILED]
    assert sum(r.alert for r in results) == 1 and results[-1].fault_flag


def test_config_from_settings():
    s = replace(load_settings(), min_rise=3.0, fault_consecutive_cycles=4,
                fault_window_seconds=240, alert_cooldown_hours=1.0)
    cfg = FaultConfig.from_settings(s)
    assert (cfg.min_rise, cfg.consecutive_cycles, cfg.window_seconds, cfg.cooldown_hours) == (3.0, 4, 240, 1.0)


def test_duplicate_or_out_of_order_requests_are_ignored():
    det, st = FaultDetector(), FaultState()
    feed(det, st, [(T0, 40.0, 0), (T0 + timedelta(seconds=30), 40.0, 1)])
    before = st.to_dict()
    for ts in (T0 + timedelta(seconds=30), T0):
        assert det.observe(st, ts, 99.0, 1).event == IGNORED
    assert st.to_dict() == before


def test_naive_timestamp_is_rejected():
    with pytest.raises(ValueError):
        FaultDetector().observe(FaultState(), datetime(2026, 11, 11, 6, 0), 40.0, 0)


def test_state_survives_a_restart_via_json():
    samples = cycle(T0, *BAD_CYCLE) + cycle(T0 + timedelta(seconds=300), *BAD_CYCLE) + cycle(T0 + timedelta(seconds=600), *BAD_CYCLE)
    straight = feed(FaultDetector(), FaultState(), samples)

    det, st = FaultDetector(), FaultState()
    resumed = []
    for ts, m, p in samples:
        if ts == T0 + timedelta(seconds=45 * 10):                  # "server restart" in the middle of the data
            st = FaultState.from_dict(json.loads(json.dumps(st.to_dict())))
            det = FaultDetector()
        resumed.append(det.observe(st, ts, m, p))
    assert resumed == straight and any(r.alert for r in resumed)

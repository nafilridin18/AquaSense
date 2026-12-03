"""Unit tests for every branch of app/rules.py."""
import pytest

from app.rules import HARD_HIGH, HARD_LOW, REASONS, Decision, decide


# ---- 1. hard_low: always ON, whatever else is going on ---------------------------
@pytest.mark.parametrize("moisture", [0, 10, 29.9, 29.999])
def test_hard_low_is_on(moisture):
    assert decide(moisture) == Decision(1, "hard_low")


def test_hard_low_beats_rain_forecast_and_model():
    d = decide(15, rain_prob=100, forecast_2h=90, p_irrigate=0.0)
    assert d == Decision(1, "hard_low")


# ---- 2. hard_high: always OFF -------------------------------------------------
@pytest.mark.parametrize("moisture", [60, 60.1, 75, 100])
def test_hard_high_is_off(moisture):
    assert decide(moisture) == Decision(0, "hard_high")


def test_hard_high_beats_forecast_dry_and_model():
    assert decide(80, rain_prob=0, forecast_2h=5, p_irrigate=1.0) == Decision(0, "hard_high")


def test_band_edges_match_firmware():
    assert HARD_LOW == 30 and HARD_HIGH == 60
    assert decide(29.99).reason == "hard_low"
    assert decide(30).reason != "hard_low"       # 30 is already mid band
    assert decide(59.99).reason != "hard_high"
    assert decide(60).reason == "hard_high"      # firmware: moisture >= 60 -> OFF


# ---- 3. rain_expected --------------------------------------------------------
@pytest.mark.parametrize("rain", [60, 61, 100])
def test_rain_expected_turns_pump_off(rain):
    assert decide(45, rain_prob=rain, forecast_2h=10, p_irrigate=1.0) == Decision(0, "rain_expected")


def test_rain_below_threshold_is_ignored():
    assert decide(45, rain_prob=59.9, p_irrigate=1.0) == Decision(1, "model1")


def test_rain_threshold_is_configurable():
    assert decide(45, rain_prob=40, p_irrigate=1.0, rain_prob_threshold=40) == Decision(0, "rain_expected")
    assert decide(45, rain_prob=40, p_irrigate=1.0, rain_prob_threshold=50) == Decision(1, "model1")


# ---- 4. forecast_dry (early irrigation) -------------------------------------
def test_forecast_dry_turns_pump_on():
    assert decide(35, rain_prob=10, forecast_2h=29.9, p_irrigate=0.0) == Decision(1, "forecast_dry")


def test_forecast_exactly_30_is_not_dry():
    assert decide(35, forecast_2h=30.0, p_irrigate=0.0) == Decision(0, "model1")


def test_forecast_dry_works_without_weather_data():
    assert decide(35, forecast_2h=20) == Decision(1, "forecast_dry")


def test_rain_beats_forecast_dry():
    assert decide(35, rain_prob=80, forecast_2h=10) == Decision(0, "rain_expected")


# ---- 5. model1 --------------------------------------------------------------
@pytest.mark.parametrize("p,pump", [(1.0, 1), (0.871, 1), (0.5, 1), (0.4999, 0), (0.05, 0), (0.0, 0)])
def test_model1_threshold(p, pump):
    assert decide(45, rain_prob=10, forecast_2h=55, p_irrigate=p) == Decision(pump, "model1")


def test_model1_used_when_forecast_missing():
    assert decide(45, rain_prob=None, forecast_2h=None, p_irrigate=0.9) == Decision(1, "model1")


# ---- 6. no_weather_safe -----------------------------------------------------
def test_no_data_at_all_is_safe_off():
    assert decide(45) == Decision(0, "no_weather_safe")


def test_forecast_present_but_fine_and_no_weather_is_safe_off():
    assert decide(45, forecast_2h=50) == Decision(0, "no_weather_safe")


def test_rain_prob_only_is_safe_off_when_low():
    assert decide(45, rain_prob=10) == Decision(0, "no_weather_safe")


# ---- robustness -------------------------------------------------------------
def test_nan_inputs_are_treated_as_missing():
    nan = float("nan")
    assert decide(45, rain_prob=nan, forecast_2h=nan, p_irrigate=nan) == Decision(0, "no_weather_safe")
    assert decide(45, rain_prob=nan, forecast_2h=nan, p_irrigate=0.9) == Decision(1, "model1")


@pytest.mark.parametrize("bad", [None, float("nan")])
def test_bad_moisture_is_rejected(bad):
    with pytest.raises(ValueError):
        decide(bad)


def test_every_reason_is_reachable_and_known():
    seen = {
        decide(10).reason,
        decide(80).reason,
        decide(45, rain_prob=90).reason,
        decide(45, forecast_2h=10).reason,
        decide(45, p_irrigate=0.9).reason,
        decide(45).reason,
    }
    assert seen == set(REASONS)

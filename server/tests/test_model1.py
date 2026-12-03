"""Model 1 sanity cases (from the training notebook) and loading checks."""
import pytest

from app.models import MODEL1_FEATURES


def test_feature_order_is_fixed():
    assert MODEL1_FEATURES == ["moisture_pct", "temp", "humidity"]


@pytest.mark.parametrize(
    "case,expected_pump,expected_p",
    [
        ((15, 35, 40), 1, 1.0),
        ((45, 30, 60), 1, 0.871),
        ((80, 25, 85), 0, 0.05),
    ],
)
def test_sanity_cases(store, case, expected_pump, expected_p):
    p = store.predict_irrigation(*case)
    assert int(p >= 0.5) == expected_pump
    assert p == pytest.approx(expected_p, abs=0.005)


def test_probability_is_valid(store):
    for m in (0, 30, 45, 60, 100):
        p = store.predict_irrigation(m, 28, 70)
        assert 0.0 <= p <= 1.0


def test_models_load_once(store):
    first = store._m1
    store.load()
    assert store._m1 is first
    assert store.loaded and store.rss_after_load_mb and store.rss_after_load_mb < 512


def test_version_tag_mentions_pinned_libs(store):
    tag = store.version_tag()
    assert "sklearn1.6.1" in tag and "lightgbm4.6.0" in tag

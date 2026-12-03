"""Weather client: parsing, 10-minute cache, timeout, stale fallback, never blocking."""
import time
from dataclasses import replace
from datetime import datetime, timedelta

import httpx
import pytest

from app.config import load_settings
from app.weather import ATTRIBUTION, MAX_STALE_S, RETRY_AFTER_FAILURE_S, WeatherClient, parse_response

SETTINGS = replace(load_settings(), lat=23.8, lon=90.4, weather_cache_seconds=600, weather_timeout_seconds=5.0)


def payload(now="2026-11-11T14:15", temp=31.2, hum=62, rain=None):
    """Open-Meteo-shaped response. ``rain`` maps 'HH:MM' stamps of 2026-11-11 to probabilities."""
    start = datetime(2026, 11, 11, 0, 0)
    stamps = [(start + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(48)]
    probs = [0] * 48
    for key, value in (rain or {}).items():
        probs[stamps.index(f"2026-11-11T{key}")] = value
    return {
        "current": {"time": now, "interval": 900, "temperature_2m": temp, "relative_humidity_2m": hum},
        "hourly": {"time": stamps, "precipitation_probability": probs},
    }


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(handler, clock=None, background=False):
    clock = clock or Clock()
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return WeatherClient(SETTINGS, client=http, clock=clock, background=background), clock


# ------------------------------------------------------------------ parsing
def test_attribution_text():
    assert ATTRIBUTION == "Weather data by Open-Meteo.com"


def test_current_values_and_rain_max_over_next_3_hours():
    # now 14:15 -> stamps 15:00, 16:00, 17:00 count; 14:00 (past) and 18:00 (too far) do not
    data = payload(rain={"14:00": 99, "15:00": 10, "16:00": 70, "17:00": 20, "18:00": 95})
    w = parse_response(data)
    assert (w.temperature, w.humidity, w.rain_prob) == (31.2, 62.0, 70.0)
    assert w.has_model_inputs and not w.stale


def test_window_includes_stamp_exactly_three_hours_ahead():
    w = parse_response(payload(now="2026-11-11T14:00", rain={"14:00": 99, "17:00": 80, "18:00": 90}))
    assert w.rain_prob == 80.0       # 14:00 is "now" (excluded), 17:00 = now+3h (included)


def test_missing_probabilities_are_skipped_and_all_missing_gives_none():
    data = payload(rain={"15:00": 40})
    data["hourly"]["precipitation_probability"][data["hourly"]["time"].index("2026-11-11T16:00")] = None
    assert parse_response(data).rain_prob == 40.0
    data["hourly"]["precipitation_probability"] = [None] * 48
    w = parse_response(data)
    assert w.rain_prob is None and w.temperature == 31.2


def test_broken_shape_raises():
    with pytest.raises(KeyError):
        parse_response({"hourly": {}})


# ------------------------------------------------------------------ requests
def test_request_parameters_and_timeout():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=payload())

    client, _ = make(handler)
    assert client.get() is not None
    req = seen[0]
    assert req.url.host == "api.open-meteo.com" and req.url.path == "/v1/forecast"
    q = dict(req.url.params)
    assert q["latitude"] == "23.8" and q["longitude"] == "90.4"
    assert q["current"] == "temperature_2m,relative_humidity_2m"
    assert q["hourly"] == "precipitation_probability"
    assert q["timezone"] == "Asia/Dhaka"
    assert req.extensions["timeout"]["read"] == 5.0 and req.extensions["timeout"]["connect"] == 5.0


def test_disabled_without_coordinates_makes_no_calls():
    calls = []
    http = httpx.Client(transport=httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(200, json=payload())))
    client = WeatherClient(replace(SETTINGS, lat=None, lon=None), client=http, background=False)
    assert client.get() is None and calls == []


# --------------------------------------------------------------------- cache
def test_cache_for_10_minutes_then_refetch():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json=payload())

    client, clock = make(handler)
    client.get(); client.get()
    assert len(calls) == 1
    clock.t += 599
    client.get()
    assert len(calls) == 1
    clock.t += 2                      # 601 s: expired
    w = client.get()
    assert len(calls) == 2 and not w.stale


# ------------------------------------------------------------------ failures
@pytest.mark.parametrize(
    "handler",
    [
        lambda r: (_ for _ in ()).throw(httpx.ConnectTimeout("timeout")),
        lambda r: httpx.Response(500, text="boom"),
        lambda r: httpx.Response(200, text="not json"),
        lambda r: httpx.Response(200, json={"unexpected": True}),
    ],
    ids=["timeout", "http500", "bad-json", "bad-shape"],
)
def test_failure_without_cache_returns_none(handler):
    client, _ = make(handler)
    assert client.get() is None
    assert client.last_error


def test_failure_reuses_stale_cache_and_backs_off():
    state = {"ok": True, "calls": 0}

    def handler(request):
        state["calls"] += 1
        if state["ok"]:
            return httpx.Response(200, json=payload())
        raise httpx.ReadTimeout("slow")

    client, clock = make(handler)
    assert client.get().stale is False
    state["ok"] = False
    clock.t += 601
    w = client.get()                              # refresh fails -> old data, flagged stale
    assert w is not None and w.stale and w.rain_prob == 0.0
    assert state["calls"] == 2
    clock.t += 10
    client.get()
    assert state["calls"] == 2                    # backing off, API not hammered
    clock.t += RETRY_AFTER_FAILURE_S
    client.get()
    assert state["calls"] == 3                    # retried after the back-off


def test_cache_older_than_3_hours_is_dropped():
    state = {"ok": True}

    def handler(request):
        if state["ok"]:
            return httpx.Response(200, json=payload())
        raise httpx.ConnectError("down")

    client, clock = make(handler)
    client.get()
    state["ok"] = False
    clock.t += MAX_STALE_S - 100
    assert client.get() is not None               # still usable (stale)
    clock.t += 200
    assert client.get() is None                   # too old: fall back to the safe default


def test_recovery_after_outage():
    state = {"ok": False}

    def handler(request):
        if state["ok"]:
            return httpx.Response(200, json=payload())
        return httpx.Response(503)

    client, clock = make(handler)
    assert client.get() is None
    state["ok"] = True
    clock.t += RETRY_AFTER_FAILURE_S + 1
    assert client.get() is not None and client.last_error is None


# ----------------------------------------------------------- never blocks /predict
def test_background_refresh_does_not_block_the_caller():
    def handler(request):
        time.sleep(0.4)                           # a slow weather API
        return httpx.Response(200, json=payload())

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = WeatherClient(SETTINGS, client=http, background=True)
    started = time.perf_counter()
    first = client.get()
    assert first is None                          # nothing cached yet, answered immediately
    assert time.perf_counter() - started < 0.2
    deadline = time.time() + 3
    while client.get() is None and time.time() < deadline:
        time.sleep(0.05)
    w = client.get()
    assert w is not None and w.temperature == 31.2

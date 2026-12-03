"""Website login (admin token) and the timed manual pump override."""
from datetime import timedelta

import pytest

from helpers import KEY, FakeWeather
from test_predict import StubStore, post
from app.weather import Weather

TOKEN = "a-long-admin-token-123"
ADMIN = {"Authorization": f"Bearer {TOKEN}"}


def manual(client, action, minutes=None, device="aquasense-1", headers=ADMIN):
    body = {"device": device, "action": action}
    if minutes is not None:
        body["minutes"] = minutes
    return client.post("/api/manual", json=body, headers=headers)


@pytest.fixture
def app_(make_app):
    return make_app(admin_token=TOKEN, store_override=StubStore(p=0.0))


# ---------------------------------------------------------------------------------- auth
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": TOKEN},
                                     {"Authorization": "Basic " + TOKEN}, KEY])
def test_manual_and_me_need_the_admin_token(app_, headers):
    client, _, _ = app_
    assert client.get("/api/me", headers=headers).status_code == 401
    assert manual(client, "on", 5, headers=headers).status_code == 401
    assert client.get("/api/manual", params={"device": "aquasense-1"}, headers=headers).status_code == 401


def test_the_device_key_cannot_control_the_pump(app_):
    client, ctx, _ = app_
    assert manual(client, "on", 5, headers=KEY).status_code == 401
    assert ctx.manual.get("aquasense-1", ctx.clock()) is None


def test_admin_token_is_not_accepted_by_predict(app_):
    client, _, _ = app_
    assert post(client, 40, headers=ADMIN).status_code == 401


def test_me_confirms_the_token(app_):
    client, _, _ = app_
    assert client.get("/api/me", headers=ADMIN).json() == {"role": "admin", "max_manual_minutes": 30}


@pytest.mark.parametrize("token", [None, "short"])
def test_missing_or_short_admin_token_disables_the_admin_api(make_app, token):
    client, _, _ = make_app(admin_token=token)
    h = {"Authorization": f"Bearer {token}"} if token else {}
    assert client.get("/api/me", headers=h).status_code == 503
    assert manual(client, "on", 5, headers=h).status_code == 503
    assert post(client, 40).status_code == 200                    # the device is unaffected


def test_read_endpoints_take_the_admin_token_or_the_device_key(app_):
    client, _, _ = app_
    post(client, 40)
    for path in ("/api/latest", "/api/logs", "/api/export.csv"):
        assert client.get(path, headers=ADMIN).status_code == 200
        assert client.get(path, headers=KEY).status_code == 200
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"Authorization": "Bearer nope"}).status_code == 401


def test_website_works_with_admin_token_only(make_app):
    client, _, _ = make_app(admin_token=TOKEN, device_api_key=None)
    assert client.get("/api/me", headers=ADMIN).status_code == 200
    assert client.get("/api/latest", headers=KEY).status_code in (401, 404)


# ---------------------------------------------------------------------------- the override
def test_default_is_auto(app_):
    client, _, _ = app_
    body = client.get("/api/manual", params={"device": "aquasense-1"}, headers=ADMIN).json()
    assert body == {"device": "aquasense-1", "mode": "auto", "until": None, "seconds_left": None, "max_minutes": 30}


def test_manual_on_forces_the_pump_and_tells_the_firmware(app_):
    client, ctx, _ = app_
    assert post(client, 45).json() == {"pump": 0}
    state = manual(client, "on", 10).json()
    assert state["mode"] == "on" and state["seconds_left"] == 600
    r = post(client, 45)
    assert r.content == b'{"pump":1,"manual":1}'
    assert ctx.recorder.latest()["reason"] == "manual_on" and ctx.recorder.latest()["pump_decision"] == 1


def test_manual_on_also_works_in_the_wet_range_the_firmware_decides(app_):
    client, _, _ = app_
    manual(client, "on", 5)
    assert post(client, 75).json() == {"pump": 1, "manual": 1}


def test_manual_off_is_also_flagged_so_the_firmware_can_honour_it_below_30(app_):
    client, ctx, _ = app_
    manual(client, "off", 5)
    r = post(client, 10)
    assert r.content == b'{"pump":0,"manual":1}' and ctx.recorder.latest()["reason"] == "manual_off"


def test_override_expires_by_itself(app_):
    client, _, clock = app_
    manual(client, "on", 2)
    clock.advance(119)
    assert post(client, 45).json() == {"pump": 1, "manual": 1}
    clock.advance(2)
    assert post(client, 45).json() == {"pump": 0}
    assert client.get("/api/manual", params={"device": "aquasense-1"}, headers=ADMIN).json()["mode"] == "auto"


def test_auto_cancels_at_once(app_):
    client, _, _ = app_
    manual(client, "on", 20)
    assert manual(client, "auto").json()["mode"] == "auto"
    assert post(client, 45).json() == {"pump": 0}


def test_override_is_per_device(app_):
    client, _, _ = app_
    manual(client, "on", 5, device="aquasense-1")
    assert post(client, 45, device="other").json() == {"pump": 0}
    assert post(client, 45, device="aquasense-1").json() == {"pump": 1, "manual": 1}


def test_a_new_command_replaces_the_old_one(app_):
    client, _, _ = app_
    manual(client, "on", 5)
    manual(client, "off", 5)
    assert post(client, 45).json() == {"pump": 0, "manual": 1}


def test_seconds_left_counts_down(app_):
    client, _, clock = app_
    manual(client, "on", 5)
    clock.advance(100)
    assert client.get("/api/manual", params={"device": "aquasense-1"}, headers=ADMIN).json()["seconds_left"] == 200


@pytest.mark.parametrize("payload", [
    {"device": "d", "action": "on"},                         # no minutes
    {"device": "d", "action": "on", "minutes": 0},
    {"device": "d", "action": "on", "minutes": 31},          # over the 30 min limit
    {"device": "d", "action": "off", "minutes": 99999},
    {"device": "d", "action": "toggle", "minutes": 5},
    {"device": "", "action": "on", "minutes": 5},
    {"device": "d", "action": "on", "minutes": 5, "force": True},
    {"action": "on", "minutes": 5},
])
def test_invalid_commands_are_rejected(app_, payload):
    client, ctx, _ = app_
    assert client.post("/api/manual", json=payload, headers=ADMIN).status_code == 422
    assert ctx.manual.get("d", ctx.clock()) is None


def test_the_limit_is_configurable(make_app):
    client, _, _ = make_app(admin_token=TOKEN, manual_max_minutes=5)
    assert manual(client, "on", 6).status_code == 422
    assert manual(client, "on", 5).status_code == 200


def test_commands_are_logged_in_the_alert_table(app_):
    client, ctx, _ = app_
    manual(client, "on", 10)
    manual(client, "auto")
    ctx.recorder.flush()
    from sqlalchemy import text
    with ctx.recorder.db.engine.connect() as conn:
        rows = [tuple(r) for r in conn.execute(text("select kind, status, detail from alerts order by id")).all()]
    assert rows == [("manual_command", "set", "on for 10 min"), ("manual_command", "set", "auto")]


def test_override_does_not_break_the_fault_detector_or_logs(app_):
    client, _, _ = app_
    manual(client, "on", 5)
    post(client, 40, 1)
    assert client.get("/api/logs", headers=ADMIN).json()["rows"][0]["reason"] == "manual_on"


def test_cors_allows_the_authorization_header(make_app):
    site = "https://aquasense-ai.stratifyxglobal.com"
    client, _, _ = make_app(admin_token=TOKEN, allowed_origins=(site,))
    pre = client.options("/api/manual", headers={"Origin": site, "Access-Control-Request-Method": "POST",
                                                 "Access-Control-Request-Headers": "authorization,content-type"})
    assert pre.status_code == 200 and pre.headers["access-control-allow-origin"] == site
    allowed = pre.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed and "content-type" in allowed

# API

Base URL: `https://<your-service>.onrender.com`. All bodies are JSON. Times are UTC (ISO 8601);
the dashboard shows them in Asia/Dhaka.

## Authentication

| Header | Value | Works for |
|---|---|---|
| `X-API-Key: <DEVICE_API_KEY>` | the device key | `POST /predict`, and the read endpoints |
| `Authorization: Bearer <ADMIN_TOKEN>` | the website's admin token | the read endpoints, `/api/me`, `/api/manual` |

Wrong or missing credentials give `401`. If the server has no key configured the answer is `503`.
The admin token must have at least 16 characters, otherwise the admin API stays off (`503`).

## `POST /predict` (device)

Request:

```json
{"device": "aquasense-1", "moisture": 42, "pump": 0}
```

`device`: 1 to 64 characters. `moisture`: number from 0 to 100 (calibrated percent). `pump`: `0` or `1`,
the pump state the device reports. Extra fields are ignored. Invalid input gives `422` with a
`detail` list that names the field and the problem (the offending value is not echoed back).

Response (compact JSON; the firmware looks for the text `"pump":1`):

```json
{"pump": 1}
```

| Answer | Meaning |
|---|---|
| `{"pump":0}` / `{"pump":1}` | the decision from the rules and models |
| `{"pump":1,"manual":1}` / `{"pump":0,"manual":1}` | a manual command from the website is active |

```bash
curl -X POST "$URL/predict" -H "X-API-Key: $DEVICE_API_KEY" -H "Content-Type: application/json" \
     -d '{"device":"aquasense-1","moisture":45,"pump":0}'
```

## `GET /health` (public)

Cheap liveness check for Render; it never touches the database.

```json
{"status":"ok","version":"0.1.0","models_loaded":true,
 "storage":{"mode":"database","state":"ok","pending_rows":12,"flush_seconds":1200,"last_flush_utc":"...","last_error":null,"dropped_rows":0},
 "weather":{"enabled":true,"last_error":null,"attribution":"Weather data by Open-Meteo.com","url":"https://open-meteo.com/"},
 "time_utc":"..."}
```

`storage.state` is `pending` (no write yet), `ok` or `error` (the last database write failed; rows are kept and retried).

## `GET /api/latest?device=`

The newest reading (of all devices, or of `device`), with `age_seconds`. `404` if there is none yet.
Fields: `ts_utc, device, moisture, pump_reported, pump_decision, reason, temp, humidity, rain_prob,
p_irrigate, forecast_2h, forecast_4h, forecast_6h, forecast_12h, eta_below_30_h, fault_flag, model_versions`.
Fields that were not available are `null`.

## `GET /api/logs?limit=100&device=`

Newest first. `limit` 1 to 1000. Returns `{"source": "database+memory" | "database" | "memory", "count": n, "rows": [...]}`.
Rows not yet written to the database are included.

## `GET /api/export.csv`

All stored readings, oldest first, as a CSV download (`aquasense_readings.csv`), streamed.

## `GET /api/me` (admin)

`{"role":"admin","max_manual_minutes":30}`. The website uses it to check a token at login.

## `GET /api/manual?device=` and `POST /api/manual` (admin)

```json
{"device": "aquasense-1", "action": "on", "minutes": 10}
```

`action`: `on`, `off` or `auto` (cancels). `minutes`: 1 to `MANUAL_MAX_MINUTES` (default 30), required for `on` and `off`.
Answer:

```json
{"device":"aquasense-1","mode":"on","until":"...","seconds_left":600,"max_minutes":30}
```

A manual command replaces the decision, even the 30 and 60 % rules, until it expires. The firmware
still enforces its 60 s maximum run, the 2 minute lock-out and the sensor-error shutdown. Commands are kept
in memory (a restart cancels them) and are recorded in the `alerts` table (kind `manual_command`).

## Decision reasons

`hard_low`, `hard_high`, `rain_expected`, `forecast_dry`, `model1`, `no_weather_safe`, `manual_on`, `manual_off`
(see the table in the README).

## CORS

Browsers may call the API only from the origins in `ALLOWED_ORIGINS` (methods GET and POST;
headers `X-API-Key`, `Authorization`, `Content-Type`).

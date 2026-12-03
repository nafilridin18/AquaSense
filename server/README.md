# AquaSense AI

**A smart-irrigation decision server for an ESP32 with one soil-moisture sensor.**
The device asks the server every 30 seconds whether to water; the server answers with
`{"pump": 0}` or `{"pump": 1}`. A web dashboard shows the live state and lets the owner run
the pump by hand for a limited time. Everything runs on free tiers.

![Architecture](docs/architecture.png)

## What it does

| | |
|---|---|
| **Decides** | In the middle band (30 to 60 % soil moisture) the server weighs rain chance, a 2-hour moisture forecast and a small irrigation model. |
| **Never overrides safety** | The firmware enforces *below 30 % = on, 60 % or more = off*, a 60 s maximum pump run, a 2 min lock-out and a sensor-error shutdown. The server cannot switch these off. |
| **Keeps working when things fail** | `/predict` never waits for the weather API, the database or the e-mail service. If the server is unreachable the device falls back to its own rules. |
| **Watches the pump** | Three pump runs in a row without the soil getting wetter raise a fault flag and an e-mail alert. |
| **Shows everything** | Live dashboard with history chart, forecast, decisions with reasons, CSV export, manual pump control. |

## Decision logic

The first matching rule wins (`app/rules.py`):

| Moisture | Rule | Pump | Reason logged |
|---|---|---|---|
| below 30 % | on-device hard rule | ON | `hard_low` |
| 60 % or more | on-device hard rule | OFF | `hard_high` |
| 30 to 60 % | rain chance of the next 3 h is 60 % or more | OFF | `rain_expected` |
| 30 to 60 % | Model 2 forecasts below 30 % within 2 h | ON | `forecast_dry` |
| 30 to 60 % | Model 1 (moisture, temperature, humidity) | ON or OFF | `model1` |
| 30 to 60 % | no weather data at all | OFF | `no_weather_safe` |
| any | manual command from the website (time-limited) | as commanded | `manual_on`, `manual_off` |

The task text said "above 60 %"; the firmware turns the pump off at 60 % or more, and the
server follows the firmware so it never reports a decision the device would ignore.

## Safety design

* **Hard limits live on the device.** The firmware re-checks the 60 s cut-off after every
  blocking call (server request, e-mail). A manual command never overrides the cut-off, the
  lock-out or the sensor-error shutdown.
* **Manual commands expire.** 1 to 30 minutes, then the pump is automatic again. They live in
  memory, so a server restart also ends them. The device ignores a manual command older than 90 s.
* **Two secrets, two jobs.** The device key (`DEVICE_API_KEY`) only works for `/predict` and
  reading data; the website signs in with `ADMIN_TOKEN`, which is the only thing that can
  control the pump. Neither is stored in git.
* **No secrets in the repository.** WiFi and server keys are in `secrets.h` (git-ignored) on the
  device and in environment variables on Render.
* **Browser access is restricted** with CORS to the dashboard's own address.

## Repository layout

```
app/            FastAPI server: main, config, rules, models, weather, hourly, faults, db, alerts, manual
models/         Model 1 (decision tree) and Model 2 (LightGBM boosters), loaded from files, unchanged
tests/          pytest suite (rules, model parity, weather, hourly, faults, database, alerts, API, admin)
website/        Static dashboard (HTML/CSS/JS, no build step) for your own web hosting
firmware/       ESP32 sketch v7, secrets template and the diff against v6
docs/           API, model cards, data licences, deployment guide, architecture diagram
render.yaml     Render blueprint (free web service, one worker)
```

## Run it locally

```bash
python -m venv .venv && source .venv/bin/activate        # Python 3.13
pip install -r requirements-dev.txt
cp .env.example .env                                      # then edit the values
export $(grep -v '^#' .env | xargs)
uvicorn app.main:app --port 8000 --workers 1
pytest                                                    # the full test suite
```

Without `DATABASE_URL` the server writes to a local SQLite file (`dev.db`). Without `LAT` and
`LON` the weather is off and the middle band stays OFF (`no_weather_safe`).

## Configuration

All settings are environment variables; see [`.env.example`](.env.example) for every one with a
comment. The important ones:

| Variable | Purpose |
|---|---|
| `DEVICE_API_KEY` | Secret the ESP32 sends as `X-API-Key` |
| `ADMIN_TOKEN` | Website login and manual pump (16+ characters) |
| `DATABASE_URL` | Postgres (Neon pooled URL) or SQLite for local use |
| `LAT`, `LON` | Field location for the weather forecast |
| `ALLOWED_ORIGINS` | Dashboard address allowed to call the API |
| `EMAIL_PROVIDER`, `EMAIL_API_KEY`, `ALERT_TO_EMAIL`, `ALERT_FROM` | Pump-fault e-mail (Resend or Brevo, over HTTPS) |
| `DB_FLUSH_SECONDS` | Seconds between database writes (default 1200 for Postgres) |

### Why database writes are batched

Neon's free plan gives 100 compute-hours a month and puts the database to sleep after 5 idle
minutes. A reading every 30 s would keep it awake all month (about 180 compute-hours), so
readings are kept in memory and written in one transaction every 20 minutes. `/predict`
never touches the database. The price: if the server crashes, at most one interval of
readings is lost; pump decisions are never affected.

## API

`POST /predict` for the device; `/health`; `/api/latest`, `/api/logs`, `/api/export.csv`,
`/api/me`, `/api/manual` for the dashboard. Details and examples: [docs/API.md](docs/API.md).

## Deploy

Step by step (Neon, e-mail provider, Render, dashboard hosting, firmware, test commands):
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Models and their limits

* **Model 1** (irrigation, decision tree) was trained on a Kaggle dataset whose values look
  synthetic. It is a **demo-level** model.
* **Model 2** (moisture forecast, LightGBM) was trained on US field sensors (WSU network) with
  per-location percentile scaling. It has **not been validated on the ESP32 sensor**.
* The **30 % / 60 % hard rules always override both models.**

Full model cards, metrics and training data: [docs/MODEL_CARDS.md](docs/MODEL_CARDS.md).
Data sources and licences: [docs/DATA_LICENSES.md](docs/DATA_LICENSES.md).

## Known limitations

* Render's free web service sleeps after 15 minutes without traffic and needs about a minute to
  wake. While the device is reporting every 30 s it stays awake; after a gap, the first answer is slow.
* The firmware uses HTTPS without certificate pinning (`setInsecure`, marked TODO), so the
  server key could be read by an active man in the middle. Pinning the root certificate is the next step.
* Manual pump runs are not excluded from the pump-fault detector: watering saturated soil by hand
  can look like "the pump has no effect". Three such runs in a row would send a false alert.
* A manual command reaches the device with up to 30 s delay (the device asks every 30 s).
* The forecast needs 25 hours of gap-free history; it is empty after a long outage.

## Before you go public or commercial

* **Code licence:** none has been chosen yet; until the owner adds a `LICENSE` file, all rights are reserved.
* **Datasets:** confirm the licence of each of the three Kaggle datasets (see `docs/DATA_LICENSES.md`).
* **Weather data:** Open-Meteo's free API is for **non-commercial use** only and requires attribution
  ("Weather data by Open-Meteo.com", CC BY 4.0, shown on the dashboard). A commercial product needs their paid plan.
* **Secrets:** if the repository ever becomes public, rotate every key (WiFi, device key, admin token, e-mail key).

## Credits

Weather data by [Open-Meteo.com](https://open-meteo.com/), licensed
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

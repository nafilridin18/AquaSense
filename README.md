# AquaSense AI

Smart irrigation for an ESP32 with one soil-moisture sensor. The device asks a cloud server every
few seconds whether to water, the server decides using rules plus two small ML models, and a web
dashboard shows the live state and allows manual pump control.

**Live website:** https://aquasense-ai.stratifyxglobal.com
**Backend API (Render):** https://aquasense-ai-server.onrender.com
**GitHub repository:** https://github.com/nafilridin18/AquaSense

**Team (6 members):** Gulam Sakaria, Nafil Ardul Ridin, Hridoy, Ashraful Islam, Dristy Saha, Sumiya Akter Nirjona
(Microprocessor course project, Daffodil International University).

---

## 1. Repository structure

```
AquaSense/
├── README.md                  <- this file (map of everything)
├── .gitignore                 <- keeps secrets, venvs, caches, and local DBs out of git
├── server/                    <- backend API + AI/ML models + ESP32 firmware + tests + docs
│   ├── app/                   FastAPI backend (decision rules, weather, faults, database, alerts)
│   ├── models/
│   │   ├── irrigation/        Model 1: decision tree (irrigation_model.pkl)
│   │   └── forecast/          Model 2: LightGBM moisture forecast (boosters h2..h24 + metadata)
│   ├── tests/                 pytest suite
│   ├── firmware/              ESP32 sketch v7 (+ secrets template, diff against v6)
│   ├── docs/                  API.md, DEPLOYMENT.md, HARDWARE_AND_FIRMWARE.md, MODEL_CARDS.md, DATA_LICENSES.md, architecture diagram
│   ├── website/               older dashboard-only copy (see note below)
│   ├── render.yaml            Render blueprint
│   ├── requirements*.txt, .env.example, .python-version, pytest.ini
│   └── README.md              detailed technical README of the backend
└── website-live/              <- the live website (homepage + dashboard)
    ├── index.html             Bangla main homepage (map, calculator, pipeline, team, demo section)
    ├── css/  js/  data/  assets/fonts/
    └── dashboard/             admin dashboard (token login, history chart, manual pump)
```

**Note on the two website copies.** `website-live/` was downloaded from the running site on
3 Dec 2026 and is the current version (full homepage plus dashboard). `server/website/` is an older,
dashboard-only copy that came from GitHub. If they differ, `website-live/dashboard/` is the newer one.

## 2. How the pieces fit together

```
ESP32 + soil sensor  --POST /predict (X-API-Key)-->  FastAPI on Render  --> {"pump": 0|1}
                                                         |   |
                                          Open-Meteo weather   Neon Postgres (batched writes)
                                                         |
Website (HostNin, static HTML/JS)  --admin token-->  /api/latest, /api/logs, /api/manual
```

The firmware always enforces the safety rules itself (below 30 % = on, 60 % or more = off, 60 s
maximum run, 2 min lock-out). The server only decides inside the 30 to 60 % band, so a server
outage can never flood the field.

## 3. Where each part goes (GitHub / Render / Hugging Face / HostNin)

| Part | Folder | Goes to | Notes |
|---|---|---|---|
| All source code | `server/`, `website-live/` | **GitHub** (`nafilridin18/AquaSense`) | Source of truth. Never commit keys. |
| Backend API + both ML models | `server/app`, `server/models`, `server/render.yaml` | **Render** (free web service, Singapore) | Deploys from GitHub on every commit. The models load from local files and total about 220 MB RAM. |
| Database | (created by the server) | **Neon** Postgres | Needs `DATABASE_URL`. SQLite is used locally. |
| Website | `website-live/` | **HostNin** `public_html` of the subdomain aquasense-ai.stratifyxglobal.com | Static files, no build step. |
| ESP32 firmware | `server/firmware/aquasense_ai_v7/` | Flashed from Arduino IDE, copy kept on GitHub | WiFi and key values go into `secrets.h` (never committed). |
| Hugging Face | not used | optional | The project does not use Hugging Face today. The models could be stored on the Hub (private model repo) if you later want them outside git, but the server would then need a download step at start-up. |

## 4. Quick start (clone & run locally)

Requires **Python 3.13** (see `server/.python-version`).

### 1) Clone the repository

```bash
git clone https://github.com/nafilridin18/AquaSense.git
cd AquaSense
```

### 2) Run the backend API & AI/ML server (`server/`)

**Windows (PowerShell):**
```powershell
cd server
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Copy-Item .env.example .env
# Edit .env to set DEVICE_API_KEY and ADMIN_TOKEN, then load .env into this shell:
Get-Content .env | ForEach-Object { if ($_ -match '^\s*([^#][^=]+)=(.*)$') { Set-Item "Env:$($matches[1].Trim())" $matches[2].Trim() } }
uvicorn app.main:app --port 8000 --workers 1
```

**macOS / Linux:**
```bash
cd server
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
# Edit .env to set DEVICE_API_KEY and ADMIN_TOKEN
export $(grep -v '^#' .env | xargs)
uvicorn app.main:app --port 8000 --workers 1
```

Run the test suite from `server/`:
```bash
pytest
```

Without `DATABASE_URL` it uses a local SQLite file (`dev.db`). Without `LAT` and `LON` weather is off and the middle band stays OFF.

### 3) Run the website locally (`website-live/`)

In a second terminal from the repo root:
```bash
cd website-live
python -m http.server 8080
```
Then open `http://localhost:8080` (homepage) or `http://localhost:8080/dashboard/` (admin dashboard).
To point the local dashboard at your local backend (`http://localhost:8000`), either update `website-live/dashboard/config.js` or override the API URL on the login screen.

## 5. Deploy from scratch

Follow `server/docs/DEPLOYMENT.md` (Neon, e-mail provider, Render, website hosting, firmware).
Short version:

1. Create two different secrets: `DEVICE_API_KEY` (ESP32) and `ADMIN_TOKEN` (website login, 16+ characters).
2. Push `server/` to GitHub.
3. Render: New > Blueprint > pick the repository, fill in the variables marked in `render.yaml`.
4. Website: upload the contents of `website-live/` into the subdomain's `public_html`.
   The API address is set in `website-live/js/config.js` and `website-live/dashboard/config.js`.
5. Firmware: copy `secrets.example.h` to `secrets.h`, fill in WiFi and the device key, flash.

## 6. Papers and permissions to keep in order

* **Licence:** the repository has no `LICENSE` file yet, so all rights are reserved. Choose one (for example MIT) before sharing publicly.
* **Datasets:** confirm the licence of the three Kaggle datasets (`server/docs/DATA_LICENSES.md`) before any public or commercial use.
* **Weather data:** Open-Meteo's free API is non-commercial and needs the "Weather data by Open-Meteo.com (CC BY 4.0)" credit shown on the site.
* **Team:** keep a signed team-roles/contribution note for the 6 members, and a course submission record, for the university.
* **Secrets:** if the repository is ever made public, rotate WiFi, device key, admin token and e-mail key first.

## 7. Known limits

See `server/README.md`: Render free sleeps after 15 min idle, firmware does not pin the HTTPS
certificate yet, Model 1 is demo-level (synthetic-looking data), Model 2 is not validated on the
ESP32 sensor, and the forecast needs 25 hours of gap-free history.

## 8. Credits

Weather data by [Open-Meteo.com](https://open-meteo.com/), CC BY 4.0. Map boundaries from geoBoundaries.

## 9. What is included and what is not (read this before asking "where is X?")

**Included**
* Backend source, tests, Render blueprint, environment template (`server/.env.example`)
* Both trained models, ready to load (decision tree `.pkl`, five LightGBM boosters, feature code, metadata, parity fixture)
* ESP32 firmware v7, secrets template, diff against v6, pin map and calibration guide (`server/docs/HARDWARE_AND_FIRMWARE.md`)
* Full live website (homepage and admin dashboard) with fonts and data files
* API reference, deployment guide, model cards with metrics, dataset licences, architecture diagram

**Not included, on purpose**
* Real keys and passwords (WiFi, `DEVICE_API_KEY`, `ADMIN_TOKEN`, Neon `DATABASE_URL`, e-mail key). They live only in the Render dashboard and on the device.
* The private server-side config file on the web hosting (`aquasense-v2-private/config.php`).
* The raw Kaggle datasets. Sources and licences are in `server/docs/DATA_LICENSES.md`; download them from Kaggle.

**Not included in this repository**
* The model training notebooks or scripts. Only the trained model files and the feature code are in the repo, so the training itself cannot be re-run from here. The model cards list the data and metrics.
* A single-file firmware with WiFi and server settings written inline. The firmware v7 uses `secrets.h` (created from `secrets.example.h`).

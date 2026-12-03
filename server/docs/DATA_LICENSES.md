# Data sources and licences

**The licence of each Kaggle dataset below has not been checked. Each entry says
"TO BE CONFIRMED BY OWNER" and must be confirmed on the dataset's Kaggle page before the
project, a trained model or a derived dataset is published, shared or used commercially.**

| # | Dataset | Used for | Source | Licence |
|---|---|---|---|---|
| 1 | Smart Agriculture Dataset (author on Kaggle: `chaitanyagopidesi`), file `cropdata_updated.csv` | Model 1 (irrigation advice) | kaggle.com, search "Smart Agriculture Dataset" by chaitanyagopidesi. The notebook read it from the owner's own Kaggle copy `bmr07sakaria/agriculter`. | license: TO BE CONFIRMED BY OWNER |
| 2 | Soil Moisture Prediction (`uttamkumar15802/soil-moisture-prediction`), daily data | Loaded and explored in the Model 2 notebook; **not used by the deployed Model 2** (its model card lists only dataset 3) | kaggle.com/datasets/uttamkumar15802/soil-moisture-prediction | license: TO BE CONFIRMED BY OWNER |
| 3 | Soil Moisture Data from Field Scale Sensor Network (`sathyanarayanrao89/soil-moisture-data-from-field-scale-sensor-network`), WSU network, hourly | Model 2 (moisture forecast) | kaggle.com/datasets/sathyanarayanrao89/soil-moisture-data-from-field-scale-sensor-network | license: TO BE CONFIRMED BY OWNER |

The repository contains **no raw data**, only the two trained models derived from datasets 1 and 3,
and `models/forecast/parity_fixture.json`, a 25-value series taken from dataset 3 for the parity test.
If dataset 3's licence does not allow redistribution of derived data, replace that fixture with a
synthetic series and recompute the expected values.

## Weather data (runtime)

Weather data by [Open-Meteo.com](https://open-meteo.com/), licensed
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The attribution is shown on the
dashboard and returned by `/health`. Open-Meteo's free API is for **non-commercial use**
only (limits: under 10,000 calls a day, 5,000 an hour, 600 a minute). The server calls it at most
once per 10 minutes. A commercial deployment needs Open-Meteo's paid plan or another weather source.

## Other third-party services and software

| Service or library | Use | Terms to keep in mind |
|---|---|---|
| Render | hosting of the API | free plan: sleeps after 15 min idle, 750 instance-hours a month, not for production use |
| Neon | Postgres | free plan: 100 compute-hours a month, 1 GB |
| Resend or Brevo | alert e-mail | free-tier sending limits; the sender address or domain must be verified |
| FastAPI, scikit-learn, LightGBM, pandas, NumPy, SciPy, SQLAlchemy, httpx, psycopg | software | open-source licences (MIT, BSD, Apache 2.0, LGPL for psycopg); keep their notices if you redistribute |

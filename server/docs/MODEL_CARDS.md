# Model cards

AquaSense AI uses two small models. They only advise inside the 30 to 60 % band; the
on-device rules decide everywhere else.

## Limitations (read first)

1. **Model 2 was trained on US WSU field sensors**, with per-location percentile scaling
   (each location's 1st to 99th percentile mapped to 0 to 100 %). It is **not validated on the
   ESP32 sensor**, whose percentage comes from the owner's own dry/wet calibration.
2. **Model 1's training data looks synthetic** (see below), so it is a **demo-level model**.
3. **The 30 % / 60 % hard rules always override both models**, on the device and on the server.

## Model 1: irrigation advice

| | |
|---|---|
| Task | Should the pump run now? (binary) |
| Algorithm | scikit-learn `DecisionTreeClassifier`, `max_depth=5`, `random_state=42` |
| Inputs | `moisture_pct` (0 to 100, ESP32 calibrated), `temp` (degrees C), `humidity` (%) |
| Output | probability of "irrigate"; the server uses 0.5 as the threshold |
| File | `models/irrigation/irrigation_model.pkl` (joblib; loaded only after the class, feature names and class labels are checked) |
| Used when | moisture is 30 to 60 %, no rain is expected, no forecast says "dry soon", and temperature and humidity are known |
| Data | Kaggle "Smart Agriculture Dataset" (`cropdata_updated.csv`, 16,411 rows, 7 columns; see DATA_LICENSES.md) |
| Held-out result | 20 % stratified test split: accuracy 0.939, F1 0.923. The deployed file was then refitted on all rows, so the figures describe the split-trained version. |

**Why "demo-level":** in the first rows of the file, soil moisture rises in steps of 1 while
temperature rises in steps of 1 and humidity falls in steps of 3, the pattern of a generated table
rather than of field measurements. A one-threshold moisture-only rule scores F1 = 0 on the data,
so moisture alone does not separate its labels. Whether that relationship holds in a real field is
unknown. Treat the model as a placeholder until it is retrained on real irrigation records.

## Model 2: moisture forecast

| | |
|---|---|
| Task | Forecast soil moisture 2, 4, 6, 12 and 24 hours ahead; estimate when it will fall below 30 % |
| Algorithm | One LightGBM booster per horizon, predicting the **change** in moisture (Huber loss); forecast = current + change, clipped to 0 to 100 |
| Inputs | The last 25 hourly moisture values (21 features: lags, differences, rolling mean/std/min/max, hour of day as sine and cosine) |
| Files | `models/forecast/boosters/h{2,4,6,12,24}.txt` (text boosters, never pickles), `aqua_features.py` (the feature code shipped with the model, used unchanged), `forecast_meta.json`, `parity_fixture.json` |
| Data | WSU field-scale soil moisture sensor network, Kaggle: `VW_30cm`, hourly, 42 locations, 2007 to 2016 |
| Split | By location: 30 train, 6 validation, 6 test |
| Parity test | `tests/test_forecast_parity.py` reproduces the training fixture to within 0.001 percentage points |

**Test results** (locations never seen in training; "balanced MAE" gives moving and still samples equal weight, in percentage points; the baseline is "no change"):

| Horizon | Balanced MAE, model | Balanced MAE, no-change baseline | Gain |
|---|---|---|---|
| 2 h | 1.304 | 1.661 | 21.5 % |
| 4 h | 1.356 | 1.722 | 21.3 % |
| 6 h | 1.398 | 1.782 | 21.5 % |
| 12 h | 1.581 | 2.006 | 21.2 % |
| 24 h | 1.959 | 2.382 | 17.8 % |

Event "falls below 30 % within 12 h" (4.0 % of test rows): precision 0.84, recall 0.47, mean
error of the estimated time 2.35 h (a trend-extrapolation baseline: precision 0.31, recall 0.34, error 2.69 h).
The model misses more than half of the events, so it is a hint, not an alarm.

**How the server feeds it** (`app/hourly.py`): readings are averaged into Asia/Dhaka clock hours,
the current partial hour is included, gaps of up to 2 hours inside the data are filled by linear
interpolation, nothing is extrapolated, and the last 25 hours must be complete or the forecast is
empty (`insufficient_history`). The training data are hourly sensor values; here the values are means
of about 120 readings, which is one more reason the model needs a real-world check on the ESP32 sensor.

## Recorded versions

Training and serving use the same pinned library versions (`requirements.txt`):
scikit-learn 1.6.1, LightGBM 4.6.0, NumPy 2.1.3, pandas 2.3.3, SciPy 1.18.1, joblib 1.6.0, Python 3.13.
The stored decision rows carry a `model_versions` string such as
`m1=dtree5(sklearn1.6.1);m2=lgbm-h2/4/6/12/24(lightgbm4.6.0)`.

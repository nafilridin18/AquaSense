# Hardware and firmware guide

Everything here is taken from `firmware/aquasense_ai_v7/aquasense_ai_v7.ino` (v7). Check the
sketch itself if you change a pin or a limit.

## Pin map

| Function | ESP32 pin | Notes |
|---|---|---|
| Soil-moisture sensor (analog) | GPIO 34 | Input-only ADC pin. 20 readings are averaged each time. |
| Pump driver | GPIO 27 | GPIO 27 -> 1 kΩ resistor -> base of a 2N2222A transistor. HIGH = pump ON. |

The 2N2222A switches the pump (or a relay coil) on the load side. A bigger pump or motor needs its
own power supply, a flyback diode across the load, and a transistor or MOSFET rated for its
current; the 2N2222A is a small-signal part. Share the ground between the ESP32 and the pump supply.

## Arduino setup

* Board: an ESP32 board package (Arduino IDE).
* Extra library: **ESP Mail Client** by Mobizt. Everything else (`WiFi`, `WiFiMulti`,
  `WiFiClientSecure`, `HTTPClient`, `Preferences`) comes with the ESP32 core.
* Copy `secrets.example.h` to `secrets.h` in the same folder and fill in WiFi (two networks are
  supported), the server URL (`.../predict`), the device key (same value as `DEVICE_API_KEY` on
  Render) and the optional Gmail settings (use a Gmail App Password).
* `secrets.h` is git-ignored. Never commit it.

## Calibration

Open the Serial Monitor. Send `d` while the sensor is in dry soil and `w` while it is in wet soil.
The raw values are stored on the device (`Preferences`). If the two values are closer than 100 the
calibration is treated as invalid and the moisture reads 0 %.

## Safety rules enforced on the device

| Rule | Value in v7 |
|---|---|
| Below this moisture the pump must run | 30 % (`DRY_PERCENT`) |
| At or above this moisture the pump must stop | 60 % (`WET_PERCENT`) |
| Longest single pump run | 60 s (`MAX_PUMP_RUN_MS`), checked again after every blocking call |
| Lock-out after hitting the maximum | 2 min (`PUMP_LOCKOUT_MS`) |
| Sensor error | pump shuts off |
| No fresh server answer | middle band (30 to 60 %) stays OFF (`FALLBACK_MID_BAND_ON = false`) |
| Manual command from the website | accepted while at most 90 s old; never overrides the 60 s cut-off, the lock-out or the sensor-error shutdown |

## Server contact

* `POST` to `SERVER_PREDICT_URL` with header `X-API-Key`; device id is `aquasense-1`.
* The v7 sketch asks the server every 30 s (`AI_INTERVAL_MS`). Timeouts: 5 s while the pump runs,
  20 s while it is off (a free Render service may need time to wake up).
* HTTPS currently skips certificate pinning (`setInsecure`, marked TODO).

## Changes from v6

See `CHANGES_v6_to_v7.diff` in the firmware folder.

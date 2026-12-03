# Deployment guide

Four free pieces: **GitHub** (code), **Neon** (database), **Render** (API), your own **web hosting**
(dashboard). Do the steps in this order. Keep every key out of git and out of chat: type them
only into the Render dashboard or into `secrets.h`.

## 0. Make two secrets

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"   # run twice
```

First value = `DEVICE_API_KEY` (the ESP32 uses it). Second = `ADMIN_TOKEN` (you type it on the
website's login page). They must be different.

## 1. GitHub

Push the repository (`git push -u origin main`). Render deploys from it.

## 2. Neon (database)

1. Sign up at neon.com and create a project. Choose the region closest to your Render region
   (Singapore: AWS `ap-southeast-1`).
2. Open **Connect** and copy the **pooled** connection string: the host contains `-pooler`, and the
   string ends with `?sslmode=require`. It looks like
   `postgresql://USER:PASSWORD@ep-xxxx-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require`.
3. This is `DATABASE_URL`. Keep it for step 4. The server creates its tables by itself on first start.

Neon Free: 100 compute-hours a month, sleeps after 5 idle minutes, 1 GB. The server batches
writes (`DB_FLUSH_SECONDS`, default 1200) so the database can sleep.

## 3. E-mail alerts (optional but recommended)

The server sends a "pump has no effect" alert over an HTTPS e-mail API (Render's free plan blocks
SMTP). Pick one:

* **Resend**: its documentation says a **verified domain** is required to send. You own
  `stratifyxglobal.com`, so add the DNS records Resend shows you (in your hosting panel under
  *Manage DNS*), wait for "Verified", create an API key, and use a sender such as
  `AquaSense AI <alerts@stratifyxglobal.com>`. Free tier: 100 mails a day, 3,000 a month.
* **Brevo**: free tier 300 mails a day. Create an API key and verify the sender you will use.
  Authenticating your own domain gives the best delivery. Brevo's rules for single-address senders
  were not confirmed while this guide was written; check the sender page in Brevo.

Without these variables the alert is simply recorded as `not_configured`; nothing else breaks.
The device can also e-mail by itself through Gmail (settings in `secrets.h`).

## 4. Render (API)

1. render.com: **New > Blueprint**, connect the GitHub repository. Render reads `render.yaml`.
2. Fill in the prompts (asked only now, at creation):

| Variable | Value |
|---|---|
| `DEVICE_API_KEY` | first secret from step 0 |
| `ADMIN_TOKEN` | second secret from step 0 |
| `DATABASE_URL` | the pooled Neon string from step 2 |
| `LAT`, `LON` | the field's latitude and longitude, for example `23.81` and `90.41` |
| `EMAIL_API_KEY`, `ALERT_TO_EMAIL`, `ALERT_FROM` | from step 3 (leave empty to skip e-mail) |

3. Deploy. The first build takes a few minutes. Open `https://<service>.onrender.com/health`:
   it should show `"status":"ok"` and `"models_loaded":true`.
4. If the service URL differs from `https://aquasense-ai-server.onrender.com` (Render adds a suffix when
   the name is taken), tell the dashboard and the firmware (steps 5 and 6).

Free plan: the service sleeps after 15 minutes without traffic and needs about a minute to wake.
It stays awake while the ESP32 reports every 30 seconds.

## 5. Dashboard on your own hosting

The `website/` folder is plain static files. Upload `index.html`, `app.js`, `style.css`,
`config.js` and `.htaccess` into the folder that your subdomain serves
(here `public_html/aquasense-ai` for `aquasense-ai.stratifyxglobal.com`). Before that, put your API
address into `config.js`:

```js
window.AQUASENSE_API = "https://<service>.onrender.com";
```

Open the subdomain and sign in with `ADMIN_TOKEN`. The login page also has a "Server address"
field to try another API without editing the file.

## 6. Firmware

1. In `firmware/aquasense_ai_v7/` copy `secrets.example.h` to `secrets.h` and fill in the WiFi names and
   passwords, `SERVER_PREDICT_URL` (`https://<service>.onrender.com/predict`) and `AI_API_KEY`
   (the same value as `DEVICE_API_KEY`).
2. Arduino IDE: board **ESP32 Dev Module**, and **Tools > Partition Scheme > Huge APP (3MB No OTA/1MB SPIFFS)**.
   With the server enabled the program is about 1.36 MB, more than the default 1.31 MB slot
   (v6, with the server disabled, was 1.31 MB).
3. Library: *ESP Mail Client* by Mobizt. Upload.
4. Serial Monitor (115200): you should see `[AI] http=200 -> pump=0` every 30 seconds.

What changed from v6 is in `firmware/CHANGES_v6_to_v7.diff`.

## 7. Test with curl

```bash
URL=https://<service>.onrender.com
KEY=<DEVICE_API_KEY>
ADMIN=<ADMIN_TOKEN>

curl -s $URL/health                                                        # status ok
curl -s -o /dev/null -w "%{http_code}\n" -X POST $URL/predict \
     -H "Content-Type: application/json" -d '{"device":"t","moisture":40,"pump":0}'   # 401 (no key)
curl -s -X POST $URL/predict -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
     -d '{"device":"curl-test","moisture":20,"pump":0}'                    # {"pump":1}
curl -s -X POST $URL/predict -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
     -d '{"device":"curl-test","moisture":75,"pump":0}'                    # {"pump":0}
curl -s $URL/api/latest -H "X-API-Key: $KEY"                               # newest reading
curl -s $URL/api/me -H "Authorization: Bearer $ADMIN"                      # {"role":"admin",...}
curl -s -X POST $URL/api/manual -H "Authorization: Bearer $ADMIN" -H "Content-Type: application/json" \
     -d '{"device":"curl-test","action":"on","minutes":1}'                 # mode "on"
curl -s -X POST $URL/predict -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
     -d '{"device":"curl-test","moisture":45,"pump":0}'                    # {"pump":1,"manual":1}
curl -s -X POST $URL/api/manual -H "Authorization: Bearer $ADMIN" -H "Content-Type: application/json" \
     -d '{"device":"curl-test","action":"auto"}'                           # back to automatic
```

Use a made-up device name (`curl-test`) so test rows do not mix with the real device. Rows are written to
the database at the next flush (up to 20 minutes); `/api/logs` and the dashboard include them at once.

## 8. After testing

* Re-lock FTP in the hosting panel if you unlocked it.
* If you ever share the repository publicly: rotate the WiFi password, `DEVICE_API_KEY`, `ADMIN_TOKEN`
  and the e-mail key first.

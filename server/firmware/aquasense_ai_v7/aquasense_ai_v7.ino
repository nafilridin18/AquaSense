/*
  AquaSense AI - v7 (soil + AI server over HTTPS + 2 WiFi)
  Soil: GPIO 34 | Pump: GPIO 27 -> 1k -> 2N2222A Base (HIGH = ON)
  Calibrate: Serial Monitor-e 'd' (shukno mati), 'w' (bhejа mati) pathan

  v5-er sob kaj thakche. Notun:
   1) Duita WiFi (WiFiMulti): jeta pabe seta-te connect hobe
   2) Email-e moisture % o somoy, ar duita email-er majhe minimum biroti
   3) Pump chalar somoy WiFi re-scan hobe na (pump bondher sidhhanto atkabe na)
  Library lagbe: ESP Mail Client (Mobizt). Baki sob ESP32 core-e ache.

  v7 (changes to v6 - see CHANGES_v6_to_v7.diff):
   1) Secrets (WiFi, Gmail, server URL, API key) moved to secrets.h (never committed)
   2) AI server enabled: HTTPS + X-API-Key header, short timeouts while the pump runs
   3) The 60 s pump cut-off is re-checked after every blocking call (AI request, e-mail)
   4) No fresh server answer -> the middle band (30-60 %) is OFF (FALLBACK_MID_BAND_ON)
   5) Manual command from the website: {"pump":1,"manual":1} / {"pump":0,"manual":1}
      overrides the 30/60 limits while it is fresh (max. 90 s old). The 60 s maximum run,
      the lock-out and the sensor-error shutdown ALWAYS win, also over a manual command.
*/

#include <WiFi.h>
#include <WiFiMulti.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <ESP_Mail_Client.h>
#include <Preferences.h>

// Secrets live in secrets.h next to this file (copy secrets.example.h and fill it in).
// secrets.h is in .gitignore: never commit it, never paste it in chat.
#include "secrets.h"

const int SOIL_PIN = 34;
const int PUMP_PIN = 27;

// ===== মাটির জন্য সীমা =====
const int DRY_PERCENT = 30;   // এর নিচে -> সেচ অবশ্যই শুরু (AI যা-ই বলুক)
const int WET_PERCENT = 60;   // এর উপরে -> সেচ অবশ্যই বন্ধ (AI যা-ই বলুক)

// ===== AI সার্ভার =====
// AI_URL and AI_API_KEY come from secrets.h. false = ignore the server (v4 behaviour).
const bool  AI_ENABLED = true;
const char* AI_URL     = SERVER_PREDICT_URL;
const char* DEVICE_ID  = "aquasense-1";
const unsigned long AI_INTERVAL_MS = 30UL * 1000UL;
const int           AI_TIMEOUT_PUMP_ON_MS  = 5000;    // pump running: never wait long
const int           AI_TIMEOUT_PUMP_OFF_MS = 20000;   // pump off: a free server may need time to wake up
// No fresh server answer: false = middle band (30-60 %) stays OFF, true = water up to 60 % like v4.
const bool FALLBACK_MID_BAND_ON = false;

// ===== পাম্প সুরক্ষা =====
const unsigned long MAX_PUMP_RUN_MS = 60UL * 1000UL;        // একটানা সর্বোচ্চ চলার সময় (নিজের পাম্পে টিউন করুন)
const unsigned long PUMP_LOCKOUT_MS = 2UL * 60UL * 1000UL;  // সীমা পার হলে এতক্ষণ বন্ধ থাকবে

const unsigned long READ_INTERVAL_MS  = 1000;
const unsigned long EMAIL_DELAY_MS    = 3000;
const unsigned long EMAIL_RETRY_MS    = 60UL * 1000UL;      // ব্যর্থ হলে আবার চেষ্টা
const unsigned long EMAIL_MIN_GAP_MS  = 3UL * 60UL * 1000UL; // দুই সফল ইমেইলের মাঝে ন্যূনতম বিরতি
const unsigned long WIFI_RETRY_MS     = 15UL * 1000UL;
// An e-mail blocks the loop. While the pump runs, only send if the pump still has this much
// time left before the 60 s cut-off (the e-mail goes out ~3 s after the pump started).
const unsigned long EMAIL_BLOCK_BUDGET_MS = 30UL * 1000UL;

Preferences prefs;
WiFiMulti wifiMulti;

int rawDry = 3100;   // ডিফল্ট: বাতাসের মান (মাটি দিয়ে ক্যালিব্রেট করুন)
int rawWet = 1300;   // ডিফল্ট আন্দাজ

bool pumpRunning = false;
unsigned long pumpStartMs = 0;
unsigned long lockoutUntilMs = 0;
int lastMoisture = 0;

int pendingEmail = 0;
unsigned long emailEventMs = 0, lastEmailTryMs = 0, lastEmailOkMs = 0;
bool emailEverTried = false;
unsigned long lastReadMs = 0, lastWifiTryMs = 0;

int aiPump = -1;                 // -1 = উত্তর নেই, 0 = বন্ধ, 1 = চালু
bool aiManual = false;           // the last answer was a manual command from the website
unsigned long aiLastOkMs = 0;
unsigned long lastAiMs = 0;

SMTPSession smtp;

void smtpCallback(SMTP_Status s) { if (s.success()) Serial.println("[Email] Sent OK"); }

void pumpOn() {
  digitalWrite(PUMP_PIN, HIGH);
  if (!pumpRunning) { pumpRunning = true; pumpStartMs = millis(); Serial.println("[Pump] ON"); }
}
void pumpOff() {
  digitalWrite(PUMP_PIN, LOW);
  if (pumpRunning) { pumpRunning = false; Serial.println("[Pump] OFF"); }
}

// The hard safety limit: called every second AND after every blocking call (AI request, e-mail).
void enforcePumpLimits() {
  unsigned long t = millis();
  if (pumpRunning && (t - pumpStartMs > MAX_PUMP_RUN_MS)) {
    pumpOff();
    lockoutUntilMs = t + PUMP_LOCKOUT_MS;
    Serial.println("[Safety] Max run time reached. Pump locked OFF for a while.");
  }
}

int readRawAveraged() {
  long sum = 0;
  for (int i = 0; i < 20; i++) { sum += analogRead(SOIL_PIN); delay(3); }
  return (int)(sum / 20);
}

bool calibrationValid() { return abs(rawWet - rawDry) >= 100; }

int rawToPercent(int raw) {
  if (!calibrationValid()) return 0;
  long p = (long)(raw - rawDry) * 100L / (rawWet - rawDry);
  return (int)constrain(p, 0, 100);
}

void handleSerialCommands() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == 'd' || c == 'D') {
      rawDry = readRawAveraged(); prefs.putInt("dry", rawDry);
      Serial.printf(">>> DRY saved: %d\n", rawDry);
    } else if (c == 'w' || c == 'W') {
      rawWet = readRawAveraged(); prefs.putInt("wet", rawWet);
      Serial.printf(">>> WET saved: %d\n", rawWet);
    }
  }
}

bool sendEmail(const char* subject, const char* body) {
  Session_Config config;
  config.server.host_name = SMTP_HOST;
  config.server.port = SMTP_PORT;
  config.login.email = SENDER_EMAIL;
  config.login.password = SENDER_APP_PASSWORD;
  config.login.user_domain = "";
  config.time.ntp_server = F("pool.ntp.org,time.nist.gov");
  config.time.gmt_offset = 6;
  config.time.day_light_offset = 0;

  SMTP_Message message;
  message.sender.name = "AquaSense AI";
  message.sender.email = SENDER_EMAIL;
  message.subject = subject;
  message.addRecipient("Owner", RECIPIENT_EMAIL);
  message.text.content = body;
  message.text.charSet = "utf-8";

  smtp.debug(0);
  smtp.callback(smtpCallback);
  if (!smtp.connect(&config)) { Serial.println("[Email] connect failed"); return false; }
  bool ok = MailClient.sendMail(&smtp, &message);
  smtp.closeSession();
  if (!ok) Serial.println("[Email] Send failed");
  return ok;
}

void queueEmail(int type) { pendingEmail = type; emailEventMs = millis(); emailEverTried = false; }

void handleEmailQueue() {
  if (pendingEmail == 0 || WiFi.status() != WL_CONNECTED) return;
  unsigned long now = millis();
  if (now - emailEventMs < EMAIL_DELAY_MS) return;
  if (lastEmailOkMs != 0 && (now - lastEmailOkMs < EMAIL_MIN_GAP_MS)) return;   // ইমেইলের বন্যা ঠেকানো
  if (emailEverTried && (now - lastEmailTryMs < EMAIL_RETRY_MS)) return;
  if (pumpRunning && (now - pumpStartMs) + EMAIL_BLOCK_BUDGET_MS >= MAX_PUMP_RUN_MS) return;   // would delay the cut-off
  lastEmailTryMs = now; emailEverTried = true;

  bool ok;
  if (pendingEmail == 1) {
    String body = String("The soil is DRY (moisture ") + lastMoisture + "%). The pump has been turned ON.";
    ok = sendEmail("AquaSense AI: Soil is DRY", body.c_str());
  } else {
    String body = String("The soil moisture reached the target level (") + lastMoisture + "%). The pump is OFF.";
    ok = sendEmail("AquaSense AI: Soil is WET", body.c_str());
  }
  enforcePumpLimits();                       // the e-mail blocked the loop: re-check the cut-off at once
  if (ok) { pendingEmail = 0; emailEverTried = false; lastEmailOkMs = millis(); }
}

// পাম্প চালু/বন্ধ করা + অবস্থা বদলালে ইমেইল
void applyPump(bool want) {
  if (want && !pumpRunning)       { pumpOn();  queueEmail(1); }
  else if (!want && pumpRunning)  { pumpOff(); queueEmail(2); }
}

// সার্ভারকে জিজ্ঞেস করে: 1 = পাম্প চালু, 0 = বন্ধ, -1 = ব্যর্থ
// পাঠায়:  {"device":"aquasense-1","moisture":42,"pump":0}   (header X-API-Key)
// আশা করে: {"pump":1}  অথবা  {"pump":1,"manual":1}  (manual = website-এর হাতে-দেওয়া কমান্ড)
int askAI(int moisture, bool &manual) {
  manual = false;
  const int timeoutMs = pumpRunning ? AI_TIMEOUT_PUMP_ON_MS : AI_TIMEOUT_PUMP_OFF_MS;
  HTTPClient http;
  WiFiClientSecure secureClient;
  WiFiClient plainClient;

  if (String(AI_URL).startsWith("https")) {
    secureClient.setInsecure();            // TODO: pin the server's root CA (setCACert). Until then a man in the
                                           // middle could read the API key; the 30/60 limits stay on the device.
    secureClient.setTimeout(timeoutMs / 1000 + 1);
    http.begin(secureClient, AI_URL);
  } else {
    http.begin(plainClient, AI_URL);       // লোকাল টেস্টের জন্য http://
  }
  http.setConnectTimeout(timeoutMs);
  http.setTimeout(timeoutMs);
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-API-Key", AI_API_KEY);

  String body = String("{\"device\":\"") + DEVICE_ID +
                "\",\"moisture\":" + moisture +
                ",\"pump\":" + (pumpRunning ? 1 : 0) + "}";

  int code = http.POST(body);
  int result = -1;
  if (code == 200) {
    String resp = http.getString();
    resp.replace(" ", "");
    if (resp.indexOf("\"pump\":1") >= 0)      result = 1;
    else if (resp.indexOf("\"pump\":0") >= 0) result = 0;
    if (result >= 0 && resp.indexOf("\"manual\":1") >= 0) manual = true;
  }
  Serial.printf("[AI] http=%d -> pump=%d%s\n", code, result, manual ? " (manual)" : "");
  http.end();
  return result;
}

void connectWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.setTxPower(WIFI_POWER_11dBm);
  wifiMulti.addAP(WIFI1_SSID, WIFI1_PASS);
  wifiMulti.addAP(WIFI2_SSID, WIFI2_PASS);

  Serial.print("[WiFi] Connecting");
  unsigned long start = millis();
  while (wifiMulti.run(8000) != WL_CONNECTED && millis() - start < 25000) { Serial.print("."); }
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("\n[WiFi] Connected to %s\n", WiFi.SSID().c_str());
  } else {
    Serial.println("\n[WiFi] Not connected, will retry (pump works offline)");
  }
}

void setup() {
  pinMode(PUMP_PIN, OUTPUT);
  digitalWrite(PUMP_PIN, LOW);
  Serial.begin(115200);
  delay(500);
  Serial.println("\n=== AquaSense AI v7 ===");

  prefs.begin("aquasense", false);
  rawDry = prefs.getInt("dry", rawDry);
  rawWet = prefs.getInt("wet", rawWet);
  Serial.printf("[Calib] DRY=%d  WET=%d\n", rawDry, rawWet);
  Serial.println("[Calib] Shukno matite 'd', bhejа matite 'w' pathan");
  Serial.printf("[AI] %s\n", AI_ENABLED ? "ENABLED" : "disabled (v4 mode)");

  analogReadResolution(12);
  pinMode(SOIL_PIN, INPUT);
  connectWiFi();
}


void loop() {
  unsigned long now = millis();

  handleSerialCommands();

  // WiFi হারালে আবার চেষ্টা: শুধু পাম্প বন্ধ থাকলে (স্ক্যানে লুপ আটকালে পাম্প বন্ধের সিদ্ধান্ত দেরি হতে পারে)
  if (!pumpRunning && WiFi.status() != WL_CONNECTED &&
      now - lastWifiTryMs > WIFI_RETRY_MS) {
    lastWifiTryMs = now;
    wifiMulti.run(8000);
  }

  if (now - lastReadMs >= READ_INTERVAL_MS) {
    lastReadMs = now;

    int raw = readRawAveraged();
    int moisture = rawToPercent(raw);
    lastMoisture = moisture;

    Serial.printf(
      "raw=%d  moisture=%d%%  pump=%s  ai=%d\n",
      raw,
      moisture,
      pumpRunning ? "ON" : "OFF",
      aiPump
    );

    if (!calibrationValid() || raw < 200 || raw > 4050) {
      pumpOff();
      Serial.println("[Error] Sensor/Calibration error! Pump OFF.");
    }

    else {
      // ১) সুরক্ষা: একটানা বেশি সময় চললে জোর করে বন্ধ
      enforcePumpLimits();

      // ২) AI সার্ভারকে জিজ্ঞেস (প্রতি AI_INTERVAL_MS পরপর)
      if (AI_ENABLED && WiFi.status() == WL_CONNECTED && (now - lastAiMs >= AI_INTERVAL_MS)) {
        lastAiMs = now;
        bool manual = false;
        int r = askAI(moisture, manual);      // blocks: up to 5 s (pump ON) / 20 s (pump OFF)
        now = millis();                       // time has passed: never decide with the old value
        enforcePumpLimits();                  // ... and re-check the 60 s cut-off right away
        if (r >= 0) { aiPump = r; aiManual = manual; aiLastOkMs = now; }
      }
      bool aiFresh = AI_ENABLED && aiPump >= 0 && (now - aiLastOkMs < 3 * AI_INTERVAL_MS);
      bool manualFresh = aiFresh && aiManual;

      // ৩) সিদ্ধান্ত
      bool want;
      if (now < lockoutUntilMs)            want = false;            // লকআউট চলছে (manual-ও এটা ভাঙতে পারে না)
      else if (manualFresh)                want = (aiPump == 1);    // website-এর হাতে-দেওয়া কমান্ড (৯০ সেকেন্ডের বেশি পুরনো হলে আর মানা হয় না)
      else if (moisture >= WET_PERCENT)    want = false;            // যথেষ্ট ভেজা: সবসময় বন্ধ
      else if (moisture < DRY_PERCENT)     want = true;             // খুব শুকনো: সবসময় চালু
      else if (aiFresh)                    want = (aiPump == 1);    // মাঝের অংশে AI সিদ্ধান্ত নেয়
      else                                 want = FALLBACK_MID_BAND_ON;   // সার্ভারের উত্তর নেই

      applyPump(want);
    }
  }

  handleEmailQueue();
}

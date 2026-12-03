// Copy this file to "secrets.h" (same folder as the .ino) and fill in YOUR values.
// secrets.h is listed in .gitignore. Never commit it, never paste it into a chat.

// ---- WiFi (the device tries both; leave WIFI2 as a placeholder if you have only one) ----
#define WIFI1_SSID "YOUR_WIFI_NAME"
#define WIFI1_PASS "YOUR_WIFI_PASSWORD"
#define WIFI2_SSID "SECOND_WIFI_NAME"
#define WIFI2_PASS "SECOND_WIFI_PASSWORD"

// ---- AquaSense AI server (Render) ----
#define SERVER_PREDICT_URL "https://YOUR-SERVICE.onrender.com/predict"
#define AI_API_KEY         "THE_SAME_VALUE_AS_DEVICE_API_KEY_ON_RENDER"

// ---- Optional e-mail from the device itself (Gmail App Password, 16 characters) ----
#define SMTP_HOST           "smtp.gmail.com"
#define SMTP_PORT           465
#define SENDER_EMAIL        "YOUR_SENDER@gmail.com"
#define SENDER_APP_PASSWORD "YOUR_APP_PASSWORD"
#define RECIPIENT_EMAIL     "YOUR_RECIPIENT@gmail.com"

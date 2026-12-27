// Copy this file to secrets.h and fill in your real values.
// Never commit secrets.h to git or share it publicly.
#pragma once

#define WIFI_SSID     "YOUR_WIFI_NAME"
#define WIFI_PASSWORD "YOUR_WIFI_PASSWORD"

// Use http:// for trusted local LAN testing, or https:// for cloud deployment.
// Do NOT point real hardware at a public demo instance.
#define SERVER_URL    "http://192.168.1.10:8000/api/reading"
#define DEVICE_KEY    "REPLACE_WITH_ROOTLINE_DEVICE_KEY"
#define PLANT_ID      "monstera"

// Required when SERVER_URL starts with "https://".
// Paste your server's PEM Root CA certificate below (TLS verification stays enabled).
static const char* ROOT_CA_CERT = "";

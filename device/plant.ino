// Rootline ESP32 firmware
// Library: ArduinoJson (v7)
// Wiring:  Capacitive sensor AOUT -> GPIO34, 1-channel relay IN -> GPIO26
// Config:  Copy device/secrets.example.h -> device/secrets.h before uploading.

#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include "secrets.h"

// Pin & calibration constants
const int SENSOR_PIN = 34;
const int RELAY_PIN  = 26;
const int DRY_RAW    = 3200;   // Measure in dry air/soil and update
const int WET_RAW    = 1400;   // Measure in wet soil and update
const int RELAY_ON   = LOW;    // Most 5V relay boards are active-low
const int RELAY_OFF  = HIGH;

// Safety guardrails (also enforced on server.py)
const int RAW_MIN_VALID = 50;    // Below this usually means shorted/unplugged wire
const int RAW_MAX_VALID = 4045;  // Above this usually means disconnected wire
unsigned long maxPumpMs  = 5000;   // Hard ceiling per burst (updated from server)
unsigned long cooldownMs = 60000;  // Minimum wait between waterings
const unsigned long LOOP_MS = 10000;

int threshold = 35;
bool autoMode = true;
bool waterRequested = false;
unsigned long lastWateredAt = 0;

bool readMoisture(int &rawOut, int &pctOut) {
  // Average 5 quick samples to reduce electrical noise
  long sum = 0;
  for (int i = 0; i < 5; i++) {
    sum += analogRead(SENSOR_PIN);
    delay(20);
  }
  rawOut = (int)(sum / 5);
  if (rawOut < RAW_MIN_VALID || rawOut > RAW_MAX_VALID) {
    pctOut = -1;
    return false;  // Reject invalid/disconnected sensor reading
  }
  pctOut = constrain(map(rawOut, DRY_RAW, WET_RAW, 0, 100), 0, 100);
  return true;
}

void ensureWiFi() {
  if (WiFi.status() == WL_CONNECTED) return;
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 8000) {
    delay(250);
  }
}

void setup() {
  Serial.begin(115200);
  digitalWrite(RELAY_PIN, RELAY_OFF);  // Keep pump OFF on boot
  pinMode(RELAY_PIN, OUTPUT);
  ensureWiFi();
}

void loop() {
  ensureWiFi();

  int raw = 0, pct = -1;
  bool valid = readMoisture(raw, pct);

  if (!valid) {
    Serial.printf("INVALID sensor reading (raw=%d) - pump blocked for safety\n", raw);
    delay(LOOP_MS);
    return;
  }

  bool cooldownReady = (lastWateredAt == 0) || (millis() - lastWateredAt >= cooldownMs);
  bool wantsWater = waterRequested || (autoMode && pct < threshold);
  bool pumpRan = false;
  int ranSeconds = 0;

  if (wantsWater && cooldownReady) {
    unsigned long runMs = min(maxPumpMs, 2000UL);  // Safe short burst so water soaks in
    Serial.printf("Watering plant=%s for %lu ms (moisture=%d%%)\n", PLANT_ID, runMs, pct);
    digitalWrite(RELAY_PIN, RELAY_ON);
    delay(runMs);
    digitalWrite(RELAY_PIN, RELAY_OFF);
    lastWateredAt = millis();
    pumpRan = true;
    ranSeconds = max(1, (int)(runMs / 1000));
  }
  String trigger = waterRequested ? "manual" : "auto";
  waterRequested = false;

  if (WiFi.status() == WL_CONNECTED) {
    HTTPClient http;
    http.begin(SERVER_URL);
    http.addHeader("Content-Type", "application/json");
    if (strlen(DEVICE_KEY) > 0) {
      http.addHeader("X-Device-Key", DEVICE_KEY);
    }

    JsonDocument doc;
    doc["plant_id"] = PLANT_ID;
    doc["moisture"] = pct;
    doc["raw"] = raw;
    doc["pump"] = pumpRan;
    if (pumpRan) {
      doc["duration_seconds"] = ranSeconds;
      doc["trigger"] = trigger;
    }

    String body;
    serializeJson(doc, body);
    int code = http.POST(body);
    if (code == 200) {
      JsonDocument resp;
      if (!deserializeJson(resp, http.getString())) {
        if (!resp["threshold"].isNull()) threshold = resp["threshold"];
        if (!resp["auto"].isNull()) autoMode = resp["auto"];
        if (!resp["water"].isNull()) waterRequested = resp["water"];
        if (!resp["max_pump_seconds"].isNull()) {
          maxPumpMs = min(10000UL, (unsigned long)resp["max_pump_seconds"].as<int>() * 1000UL);
        }
      }
    } else {
      Serial.printf("Server HTTP %d\n", code);
    }
    http.end();
  }

  Serial.printf("plant=%s raw=%d moisture=%d%% pump=%d\n", PLANT_ID, raw, pct, pumpRan);
  delay(LOOP_MS);  // Let water soak into the soil before next check
}

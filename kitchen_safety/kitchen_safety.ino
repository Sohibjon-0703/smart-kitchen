/*
  Smart Kitchen Safety Monitor - NodeMCU (ESP8266)

  Sensors:   DHT11 (D4), flame sensor DO (D6), reed switch DO (D5), light sensor (A0)
  Actuators: passive buzzer (D8), LCD 1602 I2C (SDA = D2, SCL = D1, address 0x27)
  Cloud:     Supabase REST API - tables "readings", "commands", "alerts"

  Libraries (Arduino IDE -> Library Manager):
    - LiquidCrystal I2C  (Frank de Brabander)
    - DHT sensor library (Adafruit) + Adafruit Unified Sensor
    - ArduinoJson        (Benoit Blanchon, version 7)
  ESP8266WiFi, ESP8266HTTPClient and WiFiClientSecure come with the ESP8266 board package.
*/

#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <DHT.h>
#include <ESP8266WiFi.h>
#include <ESP8266HTTPClient.h>
#include <WiFiClientSecure.h>
#include <ArduinoJson.h>

// ---------------- Fill these in ----------------
const char* WIFI_SSID     = "Sohibjon's S26 Ultra";      // must be a 2.4 GHz network
const char* WIFI_PASSWORD = "123456789";
const char* SUPABASE_URL  = "https://ujbyuuvwinqczcudiaim.supabase.co";
const char* SUPABASE_KEY  = "sb_publishable_7TahX0fftoqPTYYRmJkQpw_uVCXb9I2";

// ---------------- Pins ----------------
#define DHT_PIN     D4
#define DHT_TYPE    DHT11
#define FLAME_PIN   D6
#define REED_PIN    D5
#define BUZZER_PIN  D8
#define LIGHT_PIN   A0

// ---------------- Sensor behaviour ----------------
// Check these with the DigitalReadSerial test and flip LOW/HIGH if needed.
const int FLAME_DETECTED_VALUE = HIGH;  // value on D6 when the flame sensor sees a flame / IR
const int MAGNET_NEAR_VALUE    = LOW;  // value on D5 when the magnet is near (= window closed)

// ---------------- Thresholds ----------------
const float TEMP_WARNING  = 30.0;  // degrees C - low enough to trigger by holding the DHT11
const int   LIGHT_WARNING = 1020;  // 0-1023, on this module brighter = higher (torch ~1024)

// ---------------- Timing (milliseconds) ----------------
const unsigned long SENSOR_INTERVAL     = 2000;   // read sensors, update LCD and buzzer
const unsigned long UPLOAD_INTERVAL     = 10000;  // send a reading to Supabase
const unsigned long COMMAND_INTERVAL    = 3000;   // check the website's commands
const unsigned long WIFI_RETRY_INTERVAL = 15000;  // retry Wi-Fi if disconnected

LiquidCrystal_I2C lcd(0x27, 16, 2);
DHT dht(DHT_PIN, DHT_TYPE);

enum Status { SAFE, WARNING, DANGER };

// Latest sensor values
float temperature  = NAN;
float humidity     = NAN;
int   lightLevel   = 0;
bool  flameDetected = false;
bool  windowOpen    = false;
Status status     = SAFE;
Status lastStatus = SAFE;

// Commands from the website (commands table, row id = 1)
String mode = "auto";       // "auto" = react to sensors, "manual" = website controls the buzzer
bool   buzzerCommand = false;
String lcdMessage = "";

unsigned long lastSensorRead  = 0;
unsigned long lastUpload      = 0;
unsigned long lastCommandPoll = 0;
unsigned long lastWifiAttempt = 0;

// ---------------- Helpers ----------------

const char* statusText(Status s) {
  switch (s) {
    case DANGER:  return "DANGER";
    case WARNING: return "WARNING";
    default:      return "SAFE";
  }
}

bool wifiConnected() {
  return WiFi.status() == WL_CONNECTED;
}

// Print exactly 16 characters on one LCD row (pads with spaces, cuts longer text)
void printLine(uint8_t row, String text) {
  if (text.length() > 16) text = text.substring(0, 16);
  while (text.length() < 16) text += ' ';
  lcd.setCursor(0, row);
  lcd.print(text);
}

// One HTTPS request to the Supabase REST API. Returns true on a 2xx response.
bool supabaseRequest(const String& method, const String& path, const String& body, String* response) {
  if (!wifiConnected()) return false;

  WiFiClientSecure client;
  client.setInsecure();  // encrypted, but the server certificate is not verified (prototype limitation)

  HTTPClient http;
  http.setTimeout(5000);
  String url = String(SUPABASE_URL) + "/rest/v1/" + path;
  if (!http.begin(client, url)) {
    Serial.println("HTTP begin failed");
    return false;
  }

  http.addHeader("apikey", SUPABASE_KEY);
  // Legacy anon keys are JWTs (start with "eyJ") and also go in the Authorization header.
  if (String(SUPABASE_KEY).startsWith("eyJ")) {
    http.addHeader("Authorization", String("Bearer ") + SUPABASE_KEY);
  }
  http.addHeader("Content-Type", "application/json");
  http.addHeader("Prefer", "return=minimal");

  int code = (method == "POST") ? http.POST(body) : http.GET();
  bool ok = code >= 200 && code < 300;

  if (ok && response != nullptr) {
    *response = http.getString();
  }
  if (!ok) {
    Serial.printf("Supabase %s %s failed: %d\n", method.c_str(), path.c_str(), code);
    if (code > 0) Serial.println(http.getString());
  }
  http.end();
  return ok;
}

// ---------------- Sensors and logic ----------------

void readSensors() {
  float t = dht.readTemperature();
  float h = dht.readHumidity();
  if (!isnan(t) && !isnan(h)) {  // keep the last good values if the DHT11 misses a reading
    temperature = t;
    humidity = h;
  }
  lightLevel    = analogRead(LIGHT_PIN);
  flameDetected = digitalRead(FLAME_PIN) == FLAME_DETECTED_VALUE;
  windowOpen    = digitalRead(REED_PIN) != MAGNET_NEAR_VALUE;
}

void updateStatus() {
  bool hot    = !isnan(temperature) && temperature >= TEMP_WARNING;
  bool bright = lightLevel >= LIGHT_WARNING;

  if (flameDetected)      status = DANGER;
  else if (hot || bright) status = WARNING;
  else                    status = SAFE;
}

void updateBuzzer() {
  if (mode == "manual") {
    if (buzzerCommand) tone(BUZZER_PIN, 1500, 400);  // alarm switched on from the website
    else noTone(BUZZER_PIN);
    return;
  }

  // Automatic mode: sound depends on the status. "Buzzer ON" from the website works as an alarm test.
  if (status == DANGER)       tone(BUZZER_PIN, 2000, 600);  // long, high beep every 2 s
  else if (status == WARNING) tone(BUZZER_PIN, 1000, 150);  // short, lower beep every 2 s
  else if (buzzerCommand)     tone(BUZZER_PIN, 1500, 400);  // test alarm
  else                        noTone(BUZZER_PIN);
}

void updateLcd() {
  String line1;
  if (isnan(temperature)) {
    line1 = "T:--   H:--";
  } else {
    line1 = "T:" + String(temperature, 1) + "C H:" + String((int)humidity) + "%";
  }

  String line2;
  if (status == DANGER) {
    line2 = "FIRE! DANGER";
  } else if (status == WARNING) {
    line2 = (!isnan(temperature) && temperature >= TEMP_WARNING) ? "WARNING: HOT" : "WARNING: LIGHT";
  } else if (lcdMessage.length() > 0) {
    line2 = lcdMessage;  // message sent from the website
  } else {
    line2 = String("SAFE ") + (wifiConnected() ? "online" : "offline");
  }

  printLine(0, line1);
  printLine(1, line2);
}

void printSerial() {
  Serial.printf("T=%.1fC H=%.0f%% light=%d flame=%s window=%s status=%s mode=%s buzzer=%s wifi=%s\n",
                temperature, humidity, lightLevel,
                flameDetected ? "YES" : "no",
                windowOpen ? "open" : "closed",
                statusText(status), mode.c_str(),
                buzzerCommand ? "ON" : "off",
                wifiConnected() ? "on" : "off");
}

// ---------------- Cloud ----------------

void uploadReading() {
  JsonDocument doc;
  if (!isnan(temperature)) doc["temperature"] = temperature;
  if (!isnan(humidity))    doc["humidity"] = humidity;
  doc["light"]       = lightLevel;
  doc["flame"]       = flameDetected;
  doc["window_open"] = windowOpen;
  doc["status"]      = statusText(status);

  String body;
  serializeJson(doc, body);
  if (supabaseRequest("POST", "readings", body, nullptr)) {
    Serial.println("Reading uploaded");
  }
}

void sendAlert() {
  JsonDocument doc;
  if (status == DANGER) {
    doc["type"] = "flame";
    doc["message"] = "Flame detected in the kitchen";
  } else if (!isnan(temperature) && temperature >= TEMP_WARNING) {
    doc["type"] = "temperature";
    doc["message"] = "High temperature in the kitchen: " + String(temperature, 1) + " degrees";
  } else {
    doc["type"] = "light";
    doc["message"] = "Unusually bright light in the kitchen";
  }

  String body;
  serializeJson(doc, body);
  if (supabaseRequest("POST", "alerts", body, nullptr)) {
    Serial.println("Alert sent");
  }
}

void fetchCommands() {
  String response;
  if (!supabaseRequest("GET", "commands?id=eq.1&select=mode,buzzer,lcd_message", "", &response)) return;

  JsonDocument doc;
  if (deserializeJson(doc, response)) {
    Serial.println("Could not parse commands");
    return;
  }
  JsonObject cmd = doc[0];
  if (cmd.isNull()) return;

  String newMode   = String(cmd["mode"] | "auto");
  bool   newBuzzer = cmd["buzzer"] | false;
  String newMsg    = String(cmd["lcd_message"] | "");

  bool changed = (newMode != mode) || (newBuzzer != buzzerCommand) || (newMsg != lcdMessage);
  mode = newMode;
  buzzerCommand = newBuzzer;
  lcdMessage = newMsg;

  if (changed) {
    Serial.printf("New command: mode=%s buzzer=%s lcd=\"%s\"\n",
                  mode.c_str(), buzzerCommand ? "ON" : "off", lcdMessage.c_str());
    updateBuzzer();  // react straight away instead of waiting for the next sensor round
    updateLcd();
  }
}

// ---------------- Main ----------------

void setup() {
  Serial.begin(9600);

  pinMode(FLAME_PIN, INPUT);
  pinMode(REED_PIN, INPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  noTone(BUZZER_PIN);

  lcd.init();
  lcd.backlight();
  printLine(0, "Kitchen Safety");
  printLine(1, "Starting...");

  dht.begin();

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  lastWifiAttempt = millis();
  Serial.println("Connecting to Wi-Fi...");
}

void loop() {
  unsigned long now = millis();

  // Reconnect Wi-Fi in the background; the safety logic keeps running offline.
  if (!wifiConnected() && now - lastWifiAttempt >= WIFI_RETRY_INTERVAL) {
    lastWifiAttempt = now;
    Serial.println("Retrying Wi-Fi...");
    WiFi.disconnect();
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  }

  // Sensors, status, buzzer and LCD every 2 seconds
  if (now - lastSensorRead >= SENSOR_INTERVAL) {
    lastSensorRead = now;
    readSensors();
    updateStatus();
    updateBuzzer();
    updateLcd();
    printSerial();

    if (status != lastStatus) {
      if (status != SAFE) sendAlert();
      lastUpload = 0;  // upload a reading straight away so the website sees the change
      lastStatus = status;
    }
  }

  if (wifiConnected()) {
    if (millis() - lastCommandPoll >= COMMAND_INTERVAL) {
      lastCommandPoll = millis();
      fetchCommands();
    }
    if (lastUpload == 0 || millis() - lastUpload >= UPLOAD_INTERVAL) {
      lastUpload = millis();
      uploadReading();
    }
  }
}
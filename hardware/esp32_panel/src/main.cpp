// ASTRA fault panel for an ESP32 (a real board or Wokwi).
// It sends signed messages to hardware/panel_relay.py. It can only add or clear simulated sensor faults.
//
// Slider: drift rate. SELECT button: choose a sensor (only while the fault is off). FAULT button: turn the fault on or off.
// LED: on = connected. Screen: sensor, rate and link status.
#include <Arduino.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <HTTPClient.h>
#include <WiFi.h>
#include <Wire.h>
#include <esp_random.h>
#include <mbedtls/md.h>
#include "secrets.h"

constexpr int PIN_SLIDER = 34, PIN_SELECT = 18, PIN_FAULT = 19, PIN_LED = 2;
constexpr uint32_t HEARTBEAT_MS = 1000, SETTLE_MS = 300, DEBOUNCE_MS = 40, WIFI_RETRY_MS = 8000, LINK_LOST_MS = 4000;

struct Sensor { const char *name, *channel; float max_rate; const char *unit; };
const Sensor SENSORS[] = {
  {"Radar", "altimeter", 2.0f, "m/s"}, {"Laser", "altimeter_laser", 2.0f, "m/s"}, {"TRN", "position", 1.5f, "m/s"},
  {"Velocimeter", "velocimeter", 0.3f, "m/s2"}, {"Speed camera", "velocity_camera", 0.3f, "m/s2"}};
constexpr int SENSOR_COUNT = sizeof(SENSORS) / sizeof(SENSORS[0]);

struct Button {
  int pin;
  bool stable = HIGH, last = HIGH;
  uint32_t changed = 0;
  explicit Button(int p) : pin(p) {}
  void begin() { pinMode(pin, INPUT_PULLUP); }
  bool pressed() {                       // true once for each press
    const bool now = digitalRead(pin);
    if (now != last) { last = now; changed = millis(); }
    if (now != stable && millis() - changed >= DEBOUNCE_MS) { stable = now; return stable == LOW; }
    return false;
  }
};

Button selectButton(PIN_SELECT), faultButton(PIN_FAULT);
Adafruit_SSD1306 screen(128, 64, &Wire, -1);
bool hasScreen = false;

// The controls belong to loop(). The network task reads a copy, so slow Wi-Fi never blocks the buttons.
struct Wanted { int sensor = 0; float rate = 0; bool on = false; };
struct Link { uint32_t lastOk = 0; char message[48] = "starting"; };
Wanted wanted;
Link linkState;
SemaphoreHandle_t lock_;

String bootId, session, runId;
uint32_t seq = 0;

void setMessage(const String &text, bool ok) {
  xSemaphoreTake(lock_, portMAX_DELAY);
  strlcpy(linkState.message, text.c_str(), sizeof(linkState.message));
  if (ok) linkState.lastOk = millis();
  xSemaphoreGive(lock_);
}

String sign(const String &body) {
  uint8_t out[32];
  mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), (const uint8_t *)PANEL_KEY, strlen(PANEL_KEY),
                  (const uint8_t *)body.c_str(), body.length(), out);
  char hex[65];
  for (int i = 0; i < 32; i++) snprintf(hex + 2 * i, 3, "%02x", out[i]);
  return String(hex);
}

// The relay's replies are short, simple JSON. This reads one text value from them.
String textValue(const String &json, const char *key) {
  const String k = String("\"") + key + "\": \"";
  const int a = json.indexOf(k);
  if (a < 0) return "";
  const int b = json.indexOf('"', a + k.length());
  return b < 0 ? "" : json.substring(a + k.length(), b);
}

int request(const char *path, const String *body, String &reply) {
  HTTPClient http;
  http.setConnectTimeout(1500);
  http.setTimeout(3000);
  if (!http.begin(String(RELAY_URL) + path)) return -1;
  int code;
  if (body) {
    http.addHeader("Content-Type", "application/json");
    http.addHeader("X-Panel-Signature", sign(*body));
    code = http.POST(*body);
  } else {
    code = http.GET();
  }
  reply = code > 0 ? http.getString() : "";
  http.end();
  return code;
}

bool sendPacket(const String &faults) {
  for (int attempt = 0; attempt < 2; attempt++) {
    String reply;
    if (session.isEmpty()) {
      if (request("/hello", nullptr, reply) != 200) { setMessage("no relay", false); return false; }
      session = textValue(reply, "session");
      if (session.isEmpty()) { setMessage("bad relay reply", false); return false; }
    }
    const String body = String("{\"session\":\"") + session + "\",\"device_id\":\"" + DEVICE_ID + "\",\"boot_id\":\"" + bootId
      + "\",\"seq\":" + String(++seq) + ",\"run\":\"" + runId + "\",\"faults\":[" + faults + "]}";
    const int code = request("/panel", &body, reply);
    const String message = textValue(reply, "message");
    if (message == "new session") { session = ""; continue; }      // the relay restarted
    const String run = textValue(reply, "run");
    if (!run.isEmpty()) runId = run;
    const bool ok = code == 200 && reply.indexOf("\"ok\": true") >= 0;
    setMessage(code < 0 ? String("no relay") : message.isEmpty() ? String("error ") + code : message, ok);
    return ok;
  }
  return false;
}

String driftJson(const Wanted &w) {
  return String("{\"channel\":\"") + SENSORS[w.sensor].channel + "\",\"kind\":\"drift\",\"value\":" + String(w.rate, 2) + "}";
}
String clearJson(int sensor) { return String("{\"channel\":\"") + SENSORS[sensor].channel + "\",\"kind\":\"clear\"}"; }

void networkTask(void *) {
  Wanted sent;
  String sentRun;
  uint32_t nextBeat = 0, nextWifi = 0;
  for (;;) {
    vTaskDelay(pdMS_TO_TICKS(50));
    if (WiFi.status() != WL_CONNECTED) {
      if ((int32_t)(millis() - nextWifi) >= 0) {
        setMessage("joining Wi-Fi", false);
        WiFi.disconnect();
        WiFi.begin(WIFI_NAME, WIFI_PASSWORD, WIFI_CHANNEL);
        nextWifi = millis() + WIFI_RETRY_MS;
      }
      continue;
    }
    xSemaphoreTake(lock_, portMAX_DELAY);
    const Wanted w = wanted;
    xSemaphoreGive(lock_);
    // a new mission has no panel faults. Leave the fault off until someone turns it off and on again.
    if (sent.on && sentRun != runId) sent.on = false;
    const bool changed = w.on != sent.on || (w.on && (w.sensor != sent.sensor || w.rate != sent.rate));
    static bool needsOff = false;
    if (!w.on) needsOff = false;
    if (changed && !needsOff) {
      const String before = runId;
      if (sendPacket(w.on ? driftJson(w) : clearJson(sent.sensor))) { sent = w; sentRun = runId; }
      else if (w.on && runId != before) { needsOff = true; sent.on = false; }
      else vTaskDelay(pdMS_TO_TICKS(500));
      nextBeat = millis() + HEARTBEAT_MS;
    } else if ((int32_t)(millis() - nextBeat) >= 0) {
      const String before = runId;
      sendPacket("");
      if (w.on && !before.isEmpty() && runId != before) { needsOff = true; sent.on = false; }
      if (needsOff) setMessage("new mission: off, on", true);
      nextBeat = millis() + HEARTBEAT_MS;
    }
  }
}

void draw(const Wanted &w, bool connected, const char *message) {
  if (!hasScreen) return;
  screen.clearDisplay();
  screen.setTextColor(SSD1306_WHITE);
  screen.setTextSize(1);
  screen.setCursor(0, 0);
  screen.print("ASTRA fault panel");
  screen.setCursor(0, 14);
  screen.print(SENSORS[w.sensor].name);
  screen.setTextSize(2);
  screen.setCursor(0, 26);
  screen.print(w.rate, 2);
  screen.setTextSize(1);
  screen.print(" ");
  screen.print(SENSORS[w.sensor].unit);
  screen.setCursor(92, 30);
  screen.print(w.on ? "ON" : "OFF");
  screen.setCursor(0, 48);
  screen.print(connected ? "connected" : "NOT CONNECTED");
  screen.setCursor(0, 56);
  screen.print(String(message).substring(0, 21));
  screen.display();
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_LED, OUTPUT);
  selectButton.begin();
  faultButton.begin();
  Wire.begin();
  hasScreen = screen.begin(SSD1306_SWITCHCAPVCC, 0x3C);
  lock_ = xSemaphoreCreateMutex();
  WiFi.mode(WIFI_STA);
  char id[9];
  snprintf(id, sizeof(id), "%08lx", (unsigned long)esp_random());
  bootId = id;
  xTaskCreatePinnedToCore(networkTask, "network", 12288, nullptr, 1, nullptr, 0);
}

void loop() {
  static Wanted ui;
  static float candidate = 0;
  static uint32_t movedAt = 0, nextDraw = 0;
  if (selectButton.pressed() && !ui.on) { ui.sensor = (ui.sensor + 1) % SENSOR_COUNT; candidate = -1; }
  if (faultButton.pressed()) ui.on = !ui.on;

  // 20 steps, so small changes in the reading don't keep changing the rate. Use a value only after it has settled.
  const float rate = roundf(analogRead(PIN_SLIDER) / 4095.0f * 20.0f) / 20.0f * SENSORS[ui.sensor].max_rate;
  if (rate != candidate) { candidate = rate; movedAt = millis(); }
  if (candidate != ui.rate && millis() - movedAt >= SETTLE_MS) ui.rate = candidate;

  xSemaphoreTake(lock_, portMAX_DELAY);
  wanted = ui;
  if (wanted.rate <= 0.0f) wanted.on = false;             // a rate of 0 means there is no fault
  const Wanted shown = wanted;
  const Link link = linkState;
  xSemaphoreGive(lock_);
  const bool connected = link.lastOk && millis() - link.lastOk < LINK_LOST_MS;
  digitalWrite(PIN_LED, connected ? HIGH : LOW);
  if ((int32_t)(millis() - nextDraw) >= 0) { draw(shown, connected, link.message); nextDraw = millis() + 150; }
  delay(5);
}

#include <Arduino.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <WiFi.h>
#include <WiFiUdp.h>

// Freenove ESP32-WROVER (FNK0060) onboard blue user LED is wired to GPIO 2
// (active-HIGH with onboard current-limiting resistor). No other GPIOs are touched.
constexpr uint8_t LED_PIN = 2;
constexpr uint16_t UDP_PORT = 4210;

constexpr float DEFAULT_HZ = 1.0f;
constexpr float MIN_HZ = 0.2f;
constexpr float MAX_HZ = 30.0f;

constexpr uint32_t WIFI_DISCONNECTED_PERIOD_MS = 1500;
constexpr uint32_t WIFI_DISCONNECTED_PULSE_MS = 80;
constexpr uint32_t WIFI_RECONNECT_INTERVAL_MS = 10000;

Preferences prefs;
WiFiUDP udp;

String wifi_ssid;
String wifi_pass;
bool wifi_was_connected = false;
bool udp_started = false;
uint32_t last_wifi_attempt_ms = 0;

float target_hz = DEFAULT_HZ;
bool led_state = false;
uint32_t last_led_toggle_ms = 0;
uint32_t last_disconnected_cycle_ms = 0;

char serial_buf[256];
size_t serial_len = 0;

void setLed(bool on) {
  led_state = on;
  digitalWrite(LED_PIN, on ? HIGH : LOW);
}

void beginWifiAttempt() {
  if (wifi_ssid.length() == 0) {
    return;
  }
  last_wifi_attempt_ms = millis();
  WiFi.disconnect(false, false);
  WiFi.begin(wifi_ssid.c_str(), wifi_pass.c_str());
  WiFi.setSleep(false);  // Keep radio awake for low-latency (~2-5 ms) UDP RTT
}

void loadWifiFromNvs() {
  prefs.begin("wifi", false);
  wifi_ssid = prefs.getString("ssid", "");
  wifi_pass = prefs.getString("pass", "");
  prefs.end();
}

void saveWifiToNvs(const String& ssid, const String& pass) {
  prefs.begin("wifi", false);
  prefs.putString("ssid", ssid);
  prefs.putString("pass", pass);
  prefs.end();
  wifi_ssid = ssid;
  wifi_pass = pass;
}

void clearWifiNvs() {
  prefs.begin("wifi", false);
  prefs.clear();
  prefs.end();
  wifi_ssid = "";
  wifi_pass = "";
}

void printStatusJson() {
  JsonDocument doc;
  bool connected = (WiFi.status() == WL_CONNECTED);
  doc["connected"] = connected;
  doc["configured"] = (wifi_ssid.length() > 0);
  doc["ssid"] = wifi_ssid;
  doc["ip"] = connected ? WiFi.localIP().toString() : "";
  doc["port"] = UDP_PORT;
  doc["hz"] = target_hz;
  doc["rssi"] = connected ? WiFi.RSSI() : 0;
  doc["uptime_ms"] = millis();
  serializeJson(doc, Serial);
  Serial.println();
}

void handleSerialLine(const char* line) {
  if (line[0] == '\0') {
    return;
  }

  if (strcmp(line, "status") == 0) {
    printStatusJson();
    return;
  }

  if (strcmp(line, "clear") == 0) {
    clearWifiNvs();
    WiFi.disconnect(true, false);
    udp_started = false;
    wifi_was_connected = false;
    Serial.println("WIFI_CLEARED");
    return;
  }

  if (line[0] == '{') {
    JsonDocument doc;
    DeserializationError err = deserializeJson(doc, line);
    if (err) {
      Serial.printf("SERIAL_ERR parse=%s\n", err.c_str());
      return;
    }
    const char* cmd = doc["cmd"] | "";
    if (strcmp(cmd, "wifi") == 0) {
      const char* ssid = doc["ssid"] | "";
      const char* pass = doc["pass"] | "";
      if (ssid[0] == '\0') {
        Serial.println("SERIAL_ERR missing_ssid");
        return;
      }
      saveWifiToNvs(String(ssid), String(pass));
      Serial.println("WIFI_SAVED");
      beginWifiAttempt();
      return;
    }
  }

  Serial.println("SERIAL_ERR unknown_cmd");
}

void pollSerial() {
  while (Serial.available() > 0) {
    char c = static_cast<char>(Serial.read());
    if (c == '\r') {
      continue;
    }
    if (c == '\n') {
      serial_buf[serial_len] = '\0';
      handleSerialLine(serial_buf);
      serial_len = 0;
    } else if (serial_len < sizeof(serial_buf) - 1) {
      serial_buf[serial_len++] = c;
    }
  }
}

void pollWifi() {
  uint32_t now = millis();
  bool connected = (WiFi.status() == WL_CONNECTED);

  if (connected && !wifi_was_connected) {
    wifi_was_connected = true;
    WiFi.setSleep(false);
    if (!udp_started) {
      udp.begin(UDP_PORT);
      udp_started = true;
    }
    last_led_toggle_ms = now;
    Serial.printf("WIFI_CONNECTED ip=%s port=%u rssi=%d\n",
                  WiFi.localIP().toString().c_str(), UDP_PORT, WiFi.RSSI());
  } else if (!connected && wifi_was_connected) {
    wifi_was_connected = false;
    udp_started = false;
    last_disconnected_cycle_ms = now;
    Serial.println("WIFI_DISCONNECTED");
  }

  if (!connected && wifi_ssid.length() > 0 &&
      (now - last_wifi_attempt_ms >= WIFI_RECONNECT_INTERVAL_MS)) {
    beginWifiAttempt();
  }
}

void pollUdp() {
  if (!udp_started) {
    return;
  }

  int packet_size = udp.parsePacket();
  if (packet_size <= 0) {
    return;
  }

  char pkt[512];
  int len = udp.read(pkt, sizeof(pkt) - 1);
  if (len <= 0) {
    return;
  }
  pkt[len] = '\0';

  JsonDocument rx;
  DeserializationError err = deserializeJson(rx, pkt);
  if (err) {
    Serial.printf("UDP_ERR from=%s err=%s\n", udp.remoteIP().toString().c_str(), err.c_str());
    return;
  }

  uint32_t seq = rx["seq"] | 0;
  if (rx["hz"].is<float>()) {
    float requested = rx["hz"].as<float>();
    if (requested == 0.0f) {
      target_hz = 0.0f;
      setLed(false);
    } else if (requested < 0.0f) {
      target_hz = -1.0f;
      setLed(true);
    } else {
      if (requested < MIN_HZ) {
        requested = MIN_HZ;
      } else if (requested > MAX_HZ) {
        requested = MAX_HZ;
      }
      target_hz = requested;
      // Trigger immediate visual feedback on frequency change.
      setLed(true);
      last_led_toggle_ms = millis();
    }
  }

  JsonDocument tx;
  tx["seq"] = seq;
  tx["hz"] = target_hz;
  tx["led"] = led_state ? 1 : 0;
  tx["uptime_ms"] = millis();
  tx["rssi"] = WiFi.RSSI();
  tx["ip"] = WiFi.localIP().toString();

  char reply[256];
  size_t reply_len = serializeJson(tx, reply, sizeof(reply));
  udp.beginPacket(udp.remoteIP(), udp.remotePort());
  udp.write(reinterpret_cast<const uint8_t*>(reply), reply_len);
  udp.endPacket();

  Serial.printf("UDP_RX from=%s:%u seq=%lu hz=%.2f\n",
                udp.remoteIP().toString().c_str(), udp.remotePort(),
                static_cast<unsigned long>(seq), target_hz);
}

void updateLed() {
  uint32_t now = millis();

  if (!wifi_was_connected) {
    uint32_t elapsed = now - last_disconnected_cycle_ms;
    if (elapsed >= WIFI_DISCONNECTED_PERIOD_MS) {
      last_disconnected_cycle_ms = now;
      setLed(true);
    } else if (elapsed >= WIFI_DISCONNECTED_PULSE_MS) {
      if (led_state) {
        setLed(false);
      }
    } else if (!led_state) {
      setLed(true);
    }
    return;
  }

  if (target_hz == 0.0f) {
    if (led_state) {
      setLed(false);
    }
    return;
  }

  if (target_hz < 0.0f) {
    if (!led_state) {
      setLed(true);
    }
    return;
  }

  uint32_t half_period_ms = static_cast<uint32_t>(500.0f / target_hz);
  if (half_period_ms < 1) {
    half_period_ms = 1;
  }
  if (now - last_led_toggle_ms >= half_period_ms) {
    last_led_toggle_ms = now;
    setLed(!led_state);
  }
}

void setup() {
  pinMode(LED_PIN, OUTPUT);
  setLed(false);

  Serial.begin(115200);
  delay(200);
  Serial.println();
  Serial.println("robotparty ESP32 bidirectional UDP POC ready");

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);

  loadWifiFromNvs();
  if (wifi_ssid.length() > 0) {
    Serial.printf("WIFI_CONNECTING ssid=%s\n", wifi_ssid.c_str());
    beginWifiAttempt();
  } else {
    Serial.println("WIFI_UNCONFIGURED send {\"cmd\":\"wifi\",\"ssid\":\"...\",\"pass\":\"...\"}");
  }
}

void loop() {
  pollSerial();
  pollWifi();
  pollUdp();
  updateLed();
}

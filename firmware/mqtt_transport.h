#pragma once

#include <Arduino.h>
#include <ArduinoJson.h>
#include <PubSubClient.h>
#include <WiFi.h>
#if __has_include(<esp_random.h>)
#include <esp_random.h>
#else
#include <esp_system.h>
#endif
#include <sys/time.h>
#include <time.h>

#ifndef PARKING_NTP_SERVER
#define PARKING_NTP_SERVER "pool.ntp.org"
#endif

inline uint64_t epochMs() {
  timeval now;
  gettimeofday(&now, nullptr);
  if (now.tv_sec < 1700000000L) return 0;
  return uint64_t(now.tv_sec) * 1000 + now.tv_usec / 1000;
}

inline void newEventId(char (&id)[37]) {
  uint8_t bytes[16];
  esp_fill_random(bytes, sizeof(bytes));
  bytes[6] = (bytes[6] & 0x0F) | 0x40;
  bytes[8] = (bytes[8] & 0x3F) | 0x80;
  snprintf(id, sizeof(id), "%02x%02x%02x%02x-%02x%02x-%02x%02x-%02x%02x-%02x%02x%02x%02x%02x%02x",
           bytes[0], bytes[1], bytes[2], bytes[3], bytes[4], bytes[5], bytes[6], bytes[7],
           bytes[8], bytes[9], bytes[10], bytes[11], bytes[12], bytes[13], bytes[14], bytes[15]);
}

inline bool validId(const char *id) {
  if (!id || strlen(id) != 36) return false;
  for (int i = 0; i < 36; ++i) {
    const char c = id[i];
    if (i == 8 || i == 13 || i == 18 || i == 23) {
      if (c != '-') return false;
    } else if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) {
      return false;
    }
  }
  return true;
}

inline bool readV1(JsonDocument &doc, const uint8_t *payload, unsigned length) {
  return length <= 400 && !deserializeJson(doc, payload, length) &&
         doc["v"].is<int>() && doc["v"].as<int>() == 1;
}

class ParkingMqtt {
  WiFiClient wifi_;
  PubSubClient mqtt_{wifi_};
  const char *id_;
  char statusTopic_[64];
  char offline_[64];
  const char *const *topics_;
  size_t count_;
  bool wifiWasUp_ = false;
  unsigned long nextConnect_ = 0, lastStatus_ = 0;

  void online() {
    char status[64];
    snprintf(status, sizeof(status), "{\"v\":1,\"device_id\":\"%s\",\"online\":true}", id_);
    mqtt_.publish(statusTopic_, status, true);
    lastStatus_ = millis();
  }

public:
  ParkingMqtt(const char *id, const char *const *topics, size_t count)
      : id_(id), topics_(topics), count_(count) {}

  void begin(void (*callback)(char *, uint8_t *, unsigned)) {
    snprintf(statusTopic_, sizeof(statusTopic_), "parking/v1/devices/%s/status", id_);
    snprintf(offline_, sizeof(offline_), "{\"v\":1,\"device_id\":\"%s\",\"online\":false}", id_);
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(true);
    WiFi.begin("Wokwi-GUEST", "", 6);
    configTime(0, 0, PARKING_NTP_SERVER);
    mqtt_.setServer(PARKING_MQTT_HOST, PARKING_MQTT_PORT);
    mqtt_.setBufferSize(512);
    mqtt_.setKeepAlive(5);
    mqtt_.setSocketTimeout(2);
    mqtt_.setCallback(callback);
  }

  bool connected() { return WiFi.status() == WL_CONNECTED && mqtt_.connected(); }

  void loop() {
    if (WiFi.status() != WL_CONNECTED) {
      // Discard the old TCP transport once on link loss; reconnect and resubscribe
      // after the Wi-Fi driver restores the station connection.
      if (wifiWasUp_) wifi_.stop();
      wifiWasUp_ = false;
      return;
    }
    wifiWasUp_ = true;
    if (!mqtt_.connected()) {
      if (long(millis() - nextConnect_) < 0) return;
      nextConnect_ = millis() + 2000;
      if (!mqtt_.connect(id_, id_, PARKING_MQTT_PASSWORD, statusTopic_, 1, true, offline_)) return;
      for (size_t i = 0; i < count_; ++i) {
        if (!mqtt_.subscribe(topics_[i], 1)) {
          mqtt_.disconnect();
          return;
        }
      }
      online();
    }
    mqtt_.loop();
    if (mqtt_.connected() && millis() - lastStatus_ >= 1000) online();
  }

  void send(const char *topic, const JsonDocument &doc) {
    char payload[288];
    if (!connected() || measureJson(doc) >= sizeof(payload)) return;
    serializeJson(doc, payload, sizeof(payload));
    mqtt_.publish(topic, payload, false);
  }
};

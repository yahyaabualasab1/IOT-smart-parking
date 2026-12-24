#include <Arduino.h>
#if __has_include("mqtt_local.h")
#include "mqtt_local.h"
#endif
#ifndef PARKING_USE_MQTT
#define PARKING_USE_MQTT 0
#endif
#if PARKING_USE_MQTT
#include "mqtt_transport.h"
#endif

const int TRIG[4] = {16, 18, 21, 32};
const int ECHO[4] = {34, 35, 36, 39};
const int RED[4] = {23, 26, 33, 13};
const int GREEN[4] = {25, 27, 22, 14};
const float OCCUPIED_CM = 15.0;
const char *SPACES[] = {"P1", "P2", "P3", "P4"};

#if PARKING_USE_MQTT
const char *LED_TOPICS[] = {"parking/v1/spaces/P1/led/set", "parking/v1/spaces/P2/led/set",
                            "parking/v1/spaces/P3/led/set", "parking/v1/spaces/P4/led/set"};
ParkingMqtt radio("park-01", LED_TOPICS, 4);
struct LedLease { bool available; uint64_t until; };
LedLease leases[4]{};

void showBackendLeds() {
  const bool connected = radio.connected();
  const uint64_t now = epochMs();
  for (int i = 0; i < 4; ++i) {
    if (!connected) leases[i] = {};
    bool green = connected && now && leases[i].until > now && leases[i].available;
    digitalWrite(RED[i], green ? LOW : HIGH);
    digitalWrite(GREEN[i], green ? HIGH : LOW);
  }
}

void onLed(char *topic, uint8_t *data, unsigned length) {
  JsonDocument doc;
  if (!readV1(doc, data, length) || !doc["available"].is<bool>() ||
      !doc["valid_until_ms"].is<uint64_t>()) return;
  const char *space = doc["space_id"] | "";
  const uint64_t until = doc["valid_until_ms"].as<uint64_t>();
  uint64_t now = epochMs();
  if (!now || until <= now || until - now > 5000) return;
  for (int i = 0; i < 4; ++i) {
    if (strcmp(topic, LED_TOPICS[i]) == 0 && strcmp(space, SPACES[i]) == 0 && until >= leases[i].until) {
      leases[i] = {doc["available"].as<bool>(), until};
      break;
    }
  }
}

void reportSensor(int i, const char *state, uint64_t observed) {
  if (!observed || !radio.connected()) return;
  char topic[56], id[37];
  snprintf(topic, sizeof(topic), "parking/v1/spaces/%s/telemetry", SPACES[i]);
  newEventId(id);
  JsonDocument doc;
  doc["v"] = 1;
  doc["event_id"] = id;
  doc["device_id"] = "park-01";
  doc["space_id"] = SPACES[i];
  doc["observed_at_ms"] = observed;
  doc["sensor_status"] = state;
  radio.send(topic, doc);
}
#endif

void setup() {
  Serial.begin(115200);
  for (int i = 0; i < 4; ++i) {
    pinMode(TRIG[i], OUTPUT);
    digitalWrite(TRIG[i], LOW);
    pinMode(ECHO[i], INPUT);
    pinMode(RED[i], OUTPUT);
    pinMode(GREEN[i], OUTPUT);
    digitalWrite(RED[i], PARKING_USE_MQTT ? HIGH : LOW);
    digitalWrite(GREEN[i], LOW);
  }
#if PARKING_USE_MQTT
  radio.begin(onLed);
#endif
  Serial.println("Smart Parking System Started");
}

float readDistance(int i) {
  digitalWrite(TRIG[i], LOW);
  delayMicroseconds(2);
  digitalWrite(TRIG[i], HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG[i], LOW);
  unsigned long duration = pulseIn(ECHO[i], HIGH, 30000UL);
  return duration == 0 ? -1 : duration / 58.0;
}

void loop() {
#if PARKING_USE_MQTT
  showBackendLeds();
  radio.loop();
  showBackendLeds();
  static unsigned long lastRead = 0;
  if (millis() - lastRead < 740) {
    delay(5);
    return;
  }
  lastRead = millis();
#endif
  int emptyCount = 0, occupiedCount = 0, unknownCount = 0;
  bool printSummary = false;
  for (int i = 0; i < 4; ++i) {
    float cm = readDistance(i);
    bool valid = cm >= 1.9 && cm <= 401.0;
    bool occupied = valid && cm <= OCCUPIED_CM;
    const char *state = !valid ? "UNKNOWN" : occupied ? "OCCUPIED" : "EMPTY";
#if PARKING_USE_MQTT
    reportSensor(i, state, epochMs());
    showBackendLeds();
    radio.loop();
    showBackendLeds();
#else
    digitalWrite(RED[i], occupied ? HIGH : LOW);
    digitalWrite(GREEN[i], valid && !occupied ? HIGH : LOW);
#endif
    if (!valid) ++unknownCount;
    else if (occupied) ++occupiedCount;
    else ++emptyCount;
#if !PARKING_USE_MQTT
    // Keep the Wokwi monitor readable while still sampling every cycle.
    static int lastCm[4] = {-2, -2, -2, -2};
    static bool lastOccupied[4]{};
    int rounded = valid ? (int)(cm + 0.5f) : -1;
    if (lastCm[i] == rounded && lastOccupied[i] == occupied) {
      delay(60);
      continue;
    }
    lastCm[i] = rounded;
    lastOccupied[i] = occupied;
#endif
    printSummary = true;
    if (!valid) {
      Serial.printf("%s: %s\n", SPACES[i], state);
    } else {
      Serial.printf("%s: %s | %.2f cm\n", SPACES[i], state, cm);
    }
    delay(60);
  }
  if (printSummary) {
    Serial.printf("EMPTY: %d | OCCUPIED: %d | UNKNOWN: %d\n\n", emptyCount, occupiedCount, unknownCount);
  }
#if !PARKING_USE_MQTT
  delay(500);
#endif
}

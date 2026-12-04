#include <Arduino.h>
#include <ESP32Servo.h>
#if __has_include("mqtt_local.h")
#include "mqtt_local.h"
#endif
#ifndef PARKING_USE_MQTT
#define PARKING_USE_MQTT 0
#endif
#if PARKING_USE_MQTT
#include "mqtt_transport.h"
#endif

const int ENTRANCE_PIN = 18;
const int EXIT_PIN = 19;
const int CLOSED_ANGLE = 0;
const int OPEN_ANGLE = 90;
Servo entranceServo, exitServo;
bool entranceOpen = false, exitOpen = false;
String command;

void setGate(bool entrance, bool open) {
  Servo &servo = entrance ? entranceServo : exitServo;
  servo.write(open ? OPEN_ANGLE : CLOSED_ANGLE);
  (entrance ? entranceOpen : exitOpen) = open;
}

void printStatus() {
  Serial.printf("ENTRANCE: %s | EXIT: %s\n", entranceOpen ? "OPEN" : "CLOSED", exitOpen ? "OPEN" : "CLOSED");
}

#if PARKING_USE_MQTT
const char *GATES[] = {"entrance", "exit"};
const char *COMMAND_TOPICS[] = {"parking/v1/gates/entrance/commands", "parking/v1/gates/exit/commands"};
ParkingMqtt radio("gate-01", COMMAND_TOPICS, 2);
struct GateReceipt { char id[37]; uint64_t created; bool open; };
GateReceipt latest[2]{};

void onGateCommand(char *topic, uint8_t *data, unsigned length) {
  JsonDocument doc;
  if (!readV1(doc, data, length)) return;
  const char *id = doc["command_id"] | "";
  const char *gate = doc["gate_id"] | "";
  const char *action = doc["action"] | "";
  if (!validId(id) || (strcmp(action, "OPEN") && strcmp(action, "CLOSE"))) return;
  int index = !strcmp(topic, COMMAND_TOPICS[0]) ? 0 : !strcmp(topic, COMMAND_TOPICS[1]) ? 1 : -1;
  if (index < 0 || strcmp(gate, GATES[index]) != 0 ||
      !doc["created_at_ms"].is<uint64_t>() || !doc["expires_at_ms"].is<uint64_t>()) return;
  const uint64_t created = doc["created_at_ms"].as<uint64_t>();
  const uint64_t expires = doc["expires_at_ms"].as<uint64_t>();
  const uint64_t now = epochMs();
  if (!now || !created || expires <= now || expires <= created) return;
  const bool open = strcmp(action, "OPEN") == 0;
  auto &previous = latest[index];
  if (strcmp(previous.id, id) == 0) {
    if (previous.open != open || previous.created != created) return;
  } else {
    if (created <= previous.created) return;
    setGate(index == 0, open);
    strcpy(previous.id, id);
    previous.created = created;
    previous.open = open;
    printStatus();
  }
  JsonDocument ack;
  ack["v"] = 1;
  ack["device_id"] = "gate-01";
  ack["gate_id"] = GATES[index];
  ack["command_id"] = id;
  ack["accepted"] = true;
  char ackTopic[56];
  snprintf(ackTopic, sizeof(ackTopic), "parking/v1/gates/%s/ack", GATES[index]);
  radio.send(ackTopic, ack);
}
#endif

void handleCommand(String cmd) {
  cmd.trim();
  cmd.toUpperCase();
#if PARKING_USE_MQTT
  if (cmd != "STATUS") {
    Serial.println("Use STATUS in MQTT mode.");
    return;
  }
#else
  if (cmd == "ENTRY_OPEN") setGate(true, true);
  else if (cmd == "ENTRY_CLOSE") setGate(true, false);
  else if (cmd == "EXIT_OPEN") setGate(false, true);
  else if (cmd == "EXIT_CLOSE") setGate(false, false);
  else if (cmd != "STATUS") {
    Serial.println("Invalid command. Use ENTRY_OPEN, ENTRY_CLOSE, EXIT_OPEN, EXIT_CLOSE or STATUS.");
    return;
  }
#endif
  printStatus();
}

void setup() {
  Serial.begin(115200);
  entranceServo.setPeriodHertz(50);
  exitServo.setPeriodHertz(50);
  entranceServo.attach(ENTRANCE_PIN, 500, 2400);
  exitServo.attach(EXIT_PIN, 500, 2400);
  setGate(true, false);
  setGate(false, false);
  Serial.println("Smart Parking - ESP32 GATE Started");
  Serial.println("SIMULATION ONLY - states are commanded positions.");
#if PARKING_USE_MQTT
  radio.begin(onGateCommand);
#else
  Serial.println("Commands: ENTRY_OPEN, ENTRY_CLOSE, EXIT_OPEN, EXIT_CLOSE, STATUS");
#endif
  printStatus();
}

void loop() {
#if PARKING_USE_MQTT
  radio.loop();
#endif
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      if (command.length() > 0) handleCommand(command);
      command = "";
    } else if (command.length() < 64) {
      command += c;
    }
  }
  delay(10);
}

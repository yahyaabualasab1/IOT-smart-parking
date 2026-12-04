"""Transport shared by the PARK and GATE device simulators."""
import json
import os
from pathlib import Path
import sys
from threading import Event, Thread
from time import time_ns

from paho.mqtt import client as mqtt

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.schemas.mqtt import PREFIX  # noqa: E402


def now_ms() -> int:
    return time_ns() // 1_000_000


class Device:
    def __init__(self, name, host, port, password, *, log=print):
        self.name, self.host, self.port = name, host, port
        self.log = log
        self.connected = Event()
        self.stop_event = Event()
        self.thread = None
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=name, clean_session=True)
        self.client.username_pw_set(name, password)
        self.client.reconnect_delay_set(1, 8)
        self.client.max_queued_messages_set(16)
        self.client.will_set(self.status_topic, self.status_payload(False), qos=1, retain=True)
        self.client.on_connect = self._connected
        self.client.on_disconnect = self._disconnected
        self.client.on_message = self._message

    @property
    def status_topic(self):
        return f"{PREFIX}/devices/{self.name}/status"

    def status_payload(self, online):
        return json.dumps({"v": 1, "device_id": self.name, "online": online})

    def publish(self, topic, payload, *, retain=False):
        return self.client.publish(topic, payload, qos=1, retain=retain)

    def _connected(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self.log(f"{self.name}: broker rejected the connection")
            return
        client.subscribe([(topic, 1) for topic in self.topics])
        self.publish(self.status_topic, self.status_payload(True), retain=True)
        self.connected.set()
        self.log(f"{self.name}: connected")

    def _disconnected(self, client, userdata, flags, reason_code, properties):
        self.connected.clear()
        self.on_disconnect()

    def _message(self, client, userdata, message):
        if not message.retain and message.topic in self.topics and len(message.payload) <= 1024:
            self.on_instruction(message.topic, message.payload)

    def on_disconnect(self):
        pass

    def tick(self):
        pass

    def _run(self):
        while not self.stop_event.wait(1):
            if self.connected.is_set():
                self.publish(self.status_topic, self.status_payload(True), retain=True)
            self.tick()

    def start(self):
        self.client.connect_async(self.host, self.port, keepalive=5)
        self.client.loop_start()
        self.thread = Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join()
        if self.connected.is_set():
            try:
                self.publish(self.status_topic, self.status_payload(False), retain=True).wait_for_publish(timeout=1)
            except RuntimeError:
                pass
        self.client.disconnect()
        self.client.loop_stop()
        self.connected.clear()
        self.on_disconnect()


def connection_args(parser, key):
    args = parser.parse_args()
    profile = {}
    if args.env_file:
        from dotenv import dotenv_values

        if not args.env_file.is_file():
            parser.error("MQTT profile file is missing")
        profile = dotenv_values(args.env_file)
    password = os.getenv(key) or profile.get(key)
    host = args.host or os.getenv("PARKING_MQTT_HOST") or profile.get("PARKING_MQTT_HOST") or "127.0.0.1"
    if not password:
        parser.error(f"Configure {key} privately")
    if host not in {"127.0.0.1", "localhost", "::1"}:
        parser.error("Use a local broker")
    try:
        port = args.port or int(os.getenv("PARKING_MQTT_PORT") or profile.get("PARKING_MQTT_PORT") or "1883")
    except ValueError:
        parser.error("Invalid MQTT port")
    if not 1 <= port <= 65535:
        parser.error("Invalid MQTT port")
    return args, (host, port, password)


def add_connection_options(parser):
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--host")
    parser.add_argument("--port", type=int)

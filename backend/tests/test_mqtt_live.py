"""Opt-in acceptance tests using native Mosquitto, both devices and real JPEG OCR."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, ROUND_HALF_UP
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from threading import Event, Thread
from time import monotonic, sleep
from uuid import uuid4

from dotenv import dotenv_values
import httpx
import pytest
import uvicorn
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import GateCommand
from test_cameras import ADMIN, app_for, headers, settings


pytestmark = pytest.mark.mqtt_live
SIMULATOR = Path(__file__).resolve().parents[2] / "simulator"
SAMPLES = SIMULATOR / "anpr_samples"


def wait_for(check, timeout=12):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        try:
            found = check()
        except httpx.TransportError:
            found = False
        if found:
            return found
        sleep(0.10)
    raise AssertionError("Timed out waiting for integration state")


def free_port():
    with socket.socket() as handle:
        handle.bind(("127.0.0.1", 0))
        return handle.getsockname()[1]


class Broker:
    def __init__(self, executable, config, port):
        self.executable, self.config, self.port = executable, config, port
        self.process = None

    def start(self):
        def listening():
            if self.process.poll() is not None:
                raise AssertionError("Native broker failed to start; check port and local configuration")
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.25):
                    return True
            except OSError:
                return False

        self.process = subprocess.Popen([str(self.executable), "-c", str(self.config)],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        wait_for(listening)

    def stop(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
            self.process.wait(timeout=5)
            self.process = None


class Backend:
    def __init__(self, engine, config):
        self.engine, self.config = engine, config
        self.port = free_port()
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{self.port}", timeout=12)
        self.server = self.thread = None

    def start(self):
        app = app_for(self.engine, self.config)
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.port,
                                                    log_level="error", ws="none"))
        self.thread = Thread(target=self.server.run, daemon=True)
        self.thread.start()
        wait_for(lambda: self.http.get("/health").status_code == 200)

    def stop(self):
        if self.thread is not None:
            self.server.should_exit = True
            self.thread.join(10)
            assert not self.thread.is_alive()
            self.thread = None

    def mqtt_status(self):
        return self.http.get("/api/v1/mqtt/status", headers=ADMIN).json()

    def online(self, device):
        return self.mqtt_status()["devices"][device]["online"]

    def available(self, space):
        return next(item for item in self.http.get("/api/v1/parking/availability").json() if item["id"] == space)

    def gate_status(self, command):
        return self.http.get(f"/api/v1/gates/commands/{command}", headers=ADMIN).json()["status"]


@pytest.fixture
def live(engine, tmp_path, monkeypatch):
    if os.getenv("PARKING_MQTT_LIVE_TEST") != "1":
        pytest.skip("Set PARKING_MQTT_LIVE_TEST=1 to start native Mosquitto")
    for dependency in ("paho.mqtt.client", "cv2", "rapidocr", "onnxruntime"):
        pytest.importorskip(dependency)
    executable = Path(os.getenv("PARKING_MOSQUITTO_EXE", "C:/Program Files/mosquitto/mosquitto.exe"))
    if not executable.is_file():
        pytest.skip("Native Mosquitto executable not available")
    monkeypatch.syspath_prepend(str(SIMULATOR))
    from prepare_mqtt_demo import provision
    from park_sim import ParkSimulator
    from gate_sim import GateSimulator

    port = int(os.getenv("PARKING_MQTT_LIVE_TEST_PORT") or free_port())
    config, profile = provision(tmp_path, port, str(executable.with_name("mosquitto_passwd.exe")))
    private = dotenv_values(profile)
    options = settings(mock=False, camera_anpr_mode="REAL", mqtt_enabled=True, mqtt_port=port,
                       mqtt_password=private["PARKING_MQTT_PASSWORD"],
                       mqtt_sensor_timeout_seconds=3, mqtt_device_timeout_seconds=4,
                       gate_command_ttl_seconds=6, hourly_rate=Decimal("12.00"))
    broker = Broker(executable, config, port)
    backend = Backend(engine, options)
    park = ParkSimulator("127.0.0.1", port, private["PARKING_MQTT_PARK_PASSWORD"], initial="EMPTY")
    gate = GateSimulator("127.0.0.1", port, private["PARKING_MQTT_GATE_PASSWORD"])
    try:
        broker.start()
        backend.start()
        park.start()
        gate.start()
        wait_for(lambda: all(backend.online(device) for device in ("park-01", "gate-01")))
        yield backend, broker, park, gate, profile, private
    finally:
        gate.stop()
        park.stop()
        backend.stop()
        backend.http.close()
        broker.stop()


def camera_upload(backend, direction, filename):
    return backend.http.post(f"/api/v1/cameras/{direction}/capture",
                             content=(SAMPLES / filename).read_bytes(), headers=headers(direction, plate=None))


def cli_upload(backend, direction, profile, private):
    from test_cameras import TOKENS
    key = f"PARKING_CAMERA_{direction.upper()}_TOKEN"
    proc = subprocess.run([sys.executable, str(SIMULATOR / "camera_sim.py"), direction,
                           str(SAMPLES / "frontal.jpg"), "--env-file", str(profile),
                           "--backend-url", str(backend.http.base_url).rstrip("/")],
                          env=os.environ.copy() | {key: TOKENS[direction]},
                          capture_output=True, text=True, timeout=35)
    assert proc.returncode == 0, "Camera simulator did not accept capture"
    assert all(private[key] not in proc.stdout + proc.stderr for key in private if key.endswith(("_PASSWORD", "_TOKEN")))
    assert TOKENS[direction] not in proc.stdout + proc.stderr
    return json.loads(proc.stdout)


def gate_cycle(backend, gate, capture, direction):
    gate_id = "entrance" if direction == "entry" else "exit"
    command_id = capture["gate_command"]["id"]
    wait_for(lambda: backend.gate_status(command_id) == "ACKNOWLEDGED")
    assert gate.states[gate_id] == "OPEN"
    session = capture["session"]
    current = backend.http.get(f"/api/v1/sessions/{session['id']}", headers=ADMIN).json()
    assert current["entry_at" if direction == "entry" else "exit_at"] is None
    response = backend.http.post(f"/api/v1/simulate/{direction}/passage", headers=ADMIN,
                                 json={"session_id": session["id"], "plate_number": capture["recognition"]["plate_number"]})
    assert response.json()["status"] == ("ACTIVE" if direction == "entry" else "COMPLETED")
    close = backend.http.post(f"/api/v1/simulate/gates/{gate_id}/crossing-clear/{command_id}", headers=ADMIN)
    assert close.status_code == 201
    wait_for(lambda: backend.gate_status(close.json()["id"]) == "ACKNOWLEDGED")
    assert gate.states[gate_id] == "CLOSED"
    return response.json()


def test_full_real_camera_mqtt_and_four_space_capacity(live):
    backend, _, park, gate, profile, private = live
    wait_for(lambda: all(park.is_green(f"P{n}") for n in range(1, 5)))
    entry = cli_upload(backend, "entrance", profile, private)
    assert entry["recognition"]["source"] == "real" and entry["recognition"]["plate_number"] == "AB1234"
    space = entry["session"]["space_id"]
    assert space == "P1"
    gate_cycle(backend, gate, entry, "entry")
    park.set_sensor(space, "OCCUPIED")
    wait_for(lambda: backend.available(space)["sensor_status"] == "OCCUPIED" and not park.is_green(space))
    exit_capture = cli_upload(backend, "exit", profile, private)
    assert exit_capture["session"]["id"] == entry["session"]["id"]
    complete = gate_cycle(backend, gate, exit_capture, "exit")
    elapsed = complete["parking_duration"]
    assert elapsed > 0
    fee = (Decimal(elapsed) * 12 / 3600).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    assert Decimal(complete["fee"]) == fee
    assert not backend.available(space)["available"]
    park.set_sensor(space, "EMPTY")
    wait_for(lambda: backend.available(space)["available"] and park.is_green(space))

    denied = camera_upload(backend, "entrance", "no_plate.jpg").json()
    assert denied["recognition"]["status"] == "NO_MATCH" and denied["gate_command"] is None
    invalid = backend.http.post("/api/v1/entry/authorize", headers=ADMIN, json={"plate_number": "????"})
    assert invalid.status_code == 422
    for number, filename in enumerate(("frontal.jpg", "alternate.jpg", "angled.jpg"), 1):
        response = camera_upload(backend, "entrance", filename)
        assert response.status_code == 201
        capture = response.json()
        assert capture["session"]["space_id"] == f"P{number}"
        gate_cycle(backend, gate, capture, "entry")
    with Session(backend.engine) as db:
        previous_commands = db.scalar(select(func.count()).select_from(GateCommand))
    files = ("low_light.jpg", "blurred.jpg")
    start = Event()

    def arrive(filename):
        assert start.wait(5)
        return filename, camera_upload(backend, "entrance", filename)

    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(arrive, filename) for filename in files]
        start.set()
        outcomes = [future.result() for future in requests]
    assert sorted(reply.status_code for _, reply in outcomes) == [201, 409]
    accepted = next(reply.json() for _, reply in outcomes if reply.status_code == 201)
    rejected_file, rejected = next((filename, reply.json()) for filename, reply in outcomes if reply.status_code == 409)
    assert accepted["session"]["space_id"] == "P4"
    assert rejected["authorization_error"]["code"] == "PARKING_FULL"
    assert rejected["gate_command"] is None
    with Session(backend.engine) as db:
        assert db.scalar(select(func.count()).select_from(GateCommand)) == previous_commands + 1
    active = backend.http.get("/api/v1/sessions/active", headers=ADMIN).json()
    assert sorted(session["space_id"] for session in active) == ["P1", "P2", "P3", "P4"]
    gate_cycle(backend, gate, accepted, "entry")

    park.set_sensor("P1", "OCCUPIED")
    wait_for(lambda: backend.available("P1")["sensor_status"] == "OCCUPIED")
    departure = camera_upload(backend, "exit", "frontal.jpg")
    assert departure.status_code == 201
    gate_cycle(backend, gate, departure.json(), "exit")
    assert not backend.available("P1")["available"]
    park.set_sensor("P1", "EMPTY")
    wait_for(lambda: backend.available("P1")["available"] and park.is_green("P1"))
    replacement = camera_upload(backend, "entrance", rejected_file)
    assert replacement.status_code == 201
    assert replacement.json()["session"]["space_id"] == "P1"
    gate_cycle(backend, gate, replacement.json(), "entry")


def test_broker_loss_expiration_device_status_and_backend_restart(live):
    from app.schemas.mqtt import Telemetry
    from app.schemas.workflow import SensorStatus
    from mqtt_device import now_ms
    from paho.mqtt import client as mqtt

    backend, broker, park, gate, _, private = live
    wait_for(lambda: park.is_green("P1"))
    anon_rejected = Event()
    anonymous = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    anonymous.on_connect = lambda *args: anon_rejected.set() if args[3].is_failure else None
    anonymous.connect_async("127.0.0.1", broker.port)
    anonymous.loop_start()
    try:
        assert anon_rejected.wait(5)
    finally:
        anonymous.disconnect()
        anonymous.loop_stop()

    with park.lock:
        park.paused = True
    sleep(1.1)
    telemetry = Telemetry(v=1, device_id="park-01", space_id="P1", event_id=uuid4(),
                          observed_at_ms=now_ms(), sensor_status="OCCUPIED")
    park.report(telemetry)
    wait_for(lambda: backend.available("P1")["sensor_status"] == "OCCUPIED")
    spoof = Telemetry(v=1, device_id="park-01", space_id="P1", event_id=uuid4(),
                      observed_at_ms=now_ms(), sensor_status="EMPTY")
    gate.publish("parking/v1/spaces/P1/telemetry", spoof.model_dump_json())
    repeat = telemetry.model_copy(update={"observed_at_ms": now_ms(), "sensor_status": SensorStatus.EMPTY})
    park.report(repeat)
    wait_for(lambda: backend.available("P1")["reason"] == "SENSOR_STALE")
    assert backend.available("P1")["sensor_status"] == "OCCUPIED"
    assert backend.online("park-01")

    broker.stop()
    wait_for(lambda: not backend.mqtt_status()["broker_connected"])
    assert backend.available("P1")["reason"] == "SENSOR_OFFLINE"
    assert not park.is_green("P1")
    response = backend.http.post("/api/v1/gates/exit/commands", headers=ADMIN,
                                 json={"action": "CLOSE", "idempotency_key": "offline-expiration"})
    command = response.json()["id"]
    wait_for(lambda: backend.gate_status(command) == "EXPIRED")
    broker.start()
    wait_for(lambda: all(backend.online(device) for device in ("park-01", "gate-01")))
    assert command not in {str(key) for key in gate.applied}
    assert backend.available("P1")["reason"] == "SENSOR_STALE"

    gate.stop()
    wait_for(lambda: not backend.online("gate-01"))
    response = backend.http.post("/api/v1/gates/exit/commands", headers=ADMIN,
                                 json={"action": "CLOSE", "idempotency_key": "survive-backend-restart"})
    pending = response.json()["id"]
    backend.stop()
    backend.start()
    wait_for(lambda: backend.online("park-01"))
    assert backend.available("P1")["reason"] == "SENSOR_STALE"
    from gate_sim import GateSimulator
    replacement = GateSimulator("127.0.0.1", broker.port, private["PARKING_MQTT_GATE_PASSWORD"])
    replacement.start()
    try:
        wait_for(lambda: backend.gate_status(pending) == "ACKNOWLEDGED")
        assert pending in {str(key) for key in replacement.applied}
    finally:
        replacement.stop()
    with park.lock:
        park.paused = False
    wait_for(lambda: backend.available("P1")["available"] and park.is_green("P1"))
    park.stop()
    wait_for(lambda: not backend.online("park-01"))
    assert backend.available("P1")["reason"] == "SENSOR_OFFLINE"
    from park_sim import ParkSimulator
    replacement_park = ParkSimulator("127.0.0.1", broker.port, private["PARKING_MQTT_PARK_PASSWORD"], initial="EMPTY")
    replacement_park.start()
    try:
        wait_for(lambda: backend.available("P1")["available"] and replacement_park.is_green("P1"))
    finally:
        replacement_park.stop()


def test_real_ocr_below_configured_threshold_and_duplicate_capture(live):
    backend, _, park, gate, _, _ = live
    backend.stop()
    backend.config = backend.config.model_copy(update={"camera_anpr_min_confidence": 1.0})
    backend.start()
    wait_for(lambda: backend.online("gate-01") and park.is_green("P1"))

    assert backend.http.get("/api/v1/dashboard/overview").status_code == 401
    assert backend.http.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + "x" * 40}).status_code == 401
    invalid = backend.http.post("/api/v1/cameras/entrance/capture", content=b"invalid JPEG",
                                headers=headers("entrance", plate=None))
    assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "INVALID_JPEG"
    request_headers = headers("entrance", plate=None)
    jpeg = (SAMPLES / "frontal.jpg").read_bytes()
    response = backend.http.post("/api/v1/cameras/entrance/capture", content=jpeg, headers=request_headers)
    assert response.status_code == 201
    refused = response.json()
    assert refused["recognition"]["source"] == "real"
    assert refused["recognition"]["status"] == "LOW_CONFIDENCE"
    assert 0 < refused["recognition"]["confidence"] < 1.0
    assert refused["session"] is None and refused["gate_command"] is None
    retry = backend.http.post("/api/v1/cameras/entrance/capture", content=jpeg, headers=request_headers)
    assert retry.status_code == 409 and retry.json()["error"]["code"] == "DUPLICATE_CAPTURE"
    assert backend.http.get("/api/v1/sessions/active", headers=ADMIN).json() == []
    assert gate.states["entrance"] == "CLOSED"

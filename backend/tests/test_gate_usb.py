from pathlib import Path
from uuid import UUID, uuid4

import pytest

from test_mqtt_live import live, wait_for, camera_upload


class FakePort:
    def __init__(self):
        self.writes = []
        self.state = b"CLOSED"
        self.exit_state = b"CLOSED"

    def reset_input_buffer(self):
        pass

    def write(self, data):
        self.writes.append(data)
        if data == b"ENTRY_OPEN\n":
            self.state = b"OPEN"
        elif data == b"EXIT_OPEN\n":
            self.exit_state = b"OPEN"
        elif data == b"EXIT_CLOSE\n":
            self.exit_state = b"CLOSED"

    def read_until(self, size):
        return b"ENTRANCE: " + self.state + b" | EXIT: " + self.exit_state + b"\n"


@pytest.mark.parametrize("action", ["OPEN", "CLOSE"])
def test_exit_only(monkeypatch, action):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "simulator"))
    from gate_usb import GateUSB, GateInstruction, now_ms
    port = FakePort()
    if action == "CLOSE":
        port.exit_state = b"OPEN"
    gate = GateUSB(("localhost", 1883, "test"), port, uuid4(), action, "exit")
    assert gate.ready()
    gate.connected.set()
    replies = []
    gate.publish = lambda *args: replies.append(args)
    cmd = GateInstruction(v=1, gate_id="exit", action=action, command_id=gate.command_id,
                          created_at_ms=now_ms(), expires_at_ms=now_ms()+6000)
    gate.on_instruction(gate.topics[0], cmd.model_copy(update={"gate_id":"entrance"}).model_dump_json())
    assert not replies and port.writes == [b"STATUS\n"]
    gate.on_instruction(gate.topics[0], cmd.model_dump_json())
    assert port.writes == [b"STATUS\n", b"EXIT_" + action.encode() + b"\n"]
    assert replies[0][0] == "parking/v1/gates/exit/ack" and port.state == b"CLOSED"


def test_only_matching_live_instruction_once(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "simulator"))
    from gate_usb import EntranceUSB, GateInstruction, now_ms
    port = FakePort()
    gate = EntranceUSB(("localhost", 1883, "test"), port, uuid4(), "OPEN")
    gate.connected.set()
    replies = []
    gate.publish = lambda *args: replies.append(args)
    now = now_ms()
    command = GateInstruction(v=1, gate_id="entrance", action="OPEN", command_id=gate.command_id,
                              created_at_ms=now, expires_at_ms=now + 6000)
    for change in [dict(command_id=uuid4()), dict(action="CLOSE"), dict(gate_id="exit"),
                   dict(created_at_ms=now-100, expires_at_ms=now-10)]:
        gate.on_instruction(gate.topics[0], command.model_copy(update=change).model_dump_json())
    assert not port.writes and not replies
    for _ in range(2):
        gate.on_instruction(gate.topics[0], command.model_dump_json())
    assert port.writes == [b"ENTRY_OPEN\n"] and len(replies) == 2


@pytest.mark.mqtt_live
def test_real_ocr_mqtt_usb_entrance(live):
    from gate_usb import EntranceUSB
    backend, broker, park, simulated, _, private = live
    simulated.stop()
    wait_for(lambda: not backend.online("gate-01"))
    for i in range(2, 5):
        park.set_sensor(f"P{i}", "UNKNOWN")
    wait_for(lambda: park.is_green("P1") and not any(park.is_green(f"P{i}") for i in range(2, 5)))
    entry = camera_upload(backend, "entrance", "frontal.jpg").json()
    assert entry["session"]["space_id"] == "P1"
    command_id = entry["gate_command"]["id"]
    port = FakePort()
    gate = EntranceUSB(("127.0.0.1", broker.port, private["PARKING_MQTT_GATE_PASSWORD"]),
                       port, UUID(command_id), "OPEN")
    assert gate.ready()
    gate.start()
    try:
        wait_for(lambda: backend.gate_status(command_id) == "ACKNOWLEDGED")
        assert port.writes == [b"STATUS\n", b"ENTRY_OPEN\n"]
    finally:
        gate.stop()

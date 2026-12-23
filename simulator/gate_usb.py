"""One authorized command via local MQTT and the standalone GATE USB console."""
import argparse
from threading import Event
from time import monotonic, sleep
from uuid import UUID

from pydantic import ValidationError

from mqtt_device import Device, add_connection_options, connection_args, now_ms
from app.schemas.mqtt import GateAck, GateInstruction, PREFIX


class GateUSB(Device):
    def __init__(self, connection, port, command_id, action, direction="entrance"):
        self.prefix = {"entrance": b"ENTRY_", "exit": b"EXIT_"}[direction]
        self.direction = direction
        self.topics = (f"{PREFIX}/gates/{direction}/commands",)
        super().__init__("gate-01", *connection)
        self.serial_port = port
        self.command_id = command_id
        self.action = action
        self.sent = False
        self.confirmed = Event()
        self.failed = Event()

    def exchange(self, command, expected):
        self.serial_port.reset_input_buffer()
        self.serial_port.write(command + b"\n")
        deadline = monotonic() + 1
        while monotonic() < deadline:
            line = self.serial_port.read_until(size=100).strip()
            if line.startswith(b"ENTRANCE:"):
                if self.direction == "exit":
                    return line == b"ENTRANCE: CLOSED | EXIT: " + expected
                return line == b"ENTRANCE: " + expected + b" | EXIT: CLOSED"
        return False

    def ready(self):
        return self.exchange(b"STATUS", b"CLOSED" if self.action == "OPEN" else b"OPEN")

    def on_instruction(self, topic, payload):
        try:
            cmd = GateInstruction.model_validate_json(payload)
        except ValidationError:
            return
        if (topic != self.topics[0] or cmd.gate_id != self.direction or cmd.action != self.action
                or cmd.command_id != self.command_id or not self.connected.is_set()
                or not cmd.created_at_ms <= now_ms() < cmd.expires_at_ms):
            return
        if not self.sent:
            self.sent = True
            try:
                state = b"OPEN" if cmd.action == "OPEN" else b"CLOSED"
                if not self.exchange(self.prefix + cmd.action.encode(), state):
                    self.failed.set()
                    return
            except OSError:
                self.failed.set()
                return
            if now_ms() >= cmd.expires_at_ms:
                self.failed.set()
                return
        if not self.failed.is_set() and now_ms() < cmd.expires_at_ms:
            ack = GateAck(v=1, command_id=cmd.command_id, device_id=self.name,
                          gate_id=self.direction, accepted=True)
            self.publish(f"{PREFIX}/gates/{self.direction}/ack", ack.model_dump_json())
            self.confirmed.set()


EntranceUSB = GateUSB  # Preserve the original entrance-only caller interface.


def main():
    import serial

    parser = argparse.ArgumentParser(description=__doc__)
    add_connection_options(parser)
    parser.add_argument("--serial-port", required=True)
    parser.add_argument("--direction", choices=("entrance", "exit"), default="entrance")
    parser.add_argument("--command-id", type=UUID, required=True)
    parser.add_argument("--action", choices=["OPEN", "CLOSE"], required=True)
    parser.add_argument("--clearance-confirmed", action="store_true")
    args, connection = connection_args(parser, "PARKING_MQTT_GATE_PASSWORD")
    if args.action == "CLOSE" and not args.clearance_confirmed:
        parser.error("Verify that the crossing is clear before closing")
    port = serial.Serial(port=None, baudrate=115200, timeout=0.15, write_timeout=0.5)
    port.dtr = port.rts = False
    port.port = args.serial_port
    # The read-only dashboard poll briefly opens this port. Retry only
    # acquisition, never a movement or an acknowledgement.
    for attempt in range(6):
        try:
            port.open()
            break
        except serial.SerialException:
            if attempt == 5:
                raise
            sleep(0.1)
    with port:
        gate = GateUSB(connection, port, args.command_id, args.action, args.direction)
        if not gate.ready():
            raise SystemExit("Unexpected GATE status; no movement requested")
        gate.start()
        try:
            deadline = monotonic() + 15
            while monotonic() < deadline and not gate.failed.is_set():
                if gate.confirmed.wait(0.1):
                    print("Controller reported the commanded state. Verify movement visually.")
                    return
            raise SystemExit("No confirmation. Check the gate and backend before retrying.")
        finally:
            gate.stop()


if __name__ == "__main__":
    main()

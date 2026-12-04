"""ESP32-GATE simulator: apply timed logical commands and acknowledge them."""
import argparse
from threading import Lock

from pydantic import ValidationError

from mqtt_device import Device, add_connection_options, connection_args, now_ms
from app.schemas.mqtt import GATES, PREFIX, GateAck, GateInstruction


class GateSimulator(Device):
    topics = tuple(f"{PREFIX}/gates/{gate}/commands" for gate in GATES)

    def __init__(self, *args, **kwargs):
        super().__init__("gate-01", *args, **kwargs)
        self.lock = Lock()
        self.applied = {}
        self.states = dict.fromkeys(GATES, "CLOSED")
        self.latest = dict.fromkeys(GATES, 0)

    def on_instruction(self, topic, payload):
        try:
            command = GateInstruction.model_validate_json(payload)
        except ValidationError:
            return
        now = now_ms()
        if (topic != f"{PREFIX}/gates/{command.gate_id}/commands"
                or command.expires_at_ms <= now or not self.connected.is_set()):
            return
        with self.lock:
            self.applied = {key: old for key, old in self.applied.items() if old.expires_at_ms > now}
            previous = self.applied.get(command.command_id)
            if previous is not None and previous != command:
                return
            if previous is None:
                if command.created_at_ms <= self.latest[command.gate_id]:
                    return
                self.latest[command.gate_id] = command.created_at_ms
                self.applied[command.command_id] = command
                self.states[command.gate_id] = "OPEN" if command.action == "OPEN" else "CLOSED"
        if previous is None:
            self.log(f"{command.gate_id}: {command.action} ({command.command_id})")
        reply = GateAck(v=1, command_id=command.command_id, device_id=self.name,
                        gate_id=command.gate_id, accepted=True)
        self.publish(f"{PREFIX}/gates/{command.gate_id}/ack", reply.model_dump_json())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_connection_options(parser)
    _, connection = connection_args(parser, "PARKING_MQTT_GATE_PASSWORD")
    device = GateSimulator(*connection)
    device.start()
    print("Gate simulator running. Press Ctrl+C to stop.")
    try:
        while not device.stop_event.wait(1):
            pass
    except KeyboardInterrupt:
        pass
    finally:
        device.stop()


if __name__ == "__main__":
    main()

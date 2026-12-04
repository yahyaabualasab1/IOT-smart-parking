"""ESP32-PARK simulator: publish ultrasonic states and display backend LEDs."""
import argparse
from threading import Lock
from uuid import uuid4

from pydantic import ValidationError

from mqtt_device import Device, add_connection_options, connection_args, now_ms
from app.schemas.mqtt import PREFIX, SPACES, LedInstruction, Telemetry
from app.schemas.workflow import SensorStatus


class ParkSimulator(Device):
    topics = tuple(f"{PREFIX}/spaces/{space}/led/set" for space in SPACES)

    def __init__(self, *args, initial="UNKNOWN", **kwargs):
        super().__init__("park-01", *args, **kwargs)
        self.lock = Lock()
        self.sensors = {space: SensorStatus(initial) for space in SPACES}
        self.leds = {}
        self.paused = False

    def set_sensor(self, space, status):
        if space not in SPACES:
            raise ValueError("Use P1, P2, P3 or P4")
        with self.lock:
            self.sensors[space] = SensorStatus(status)

    def is_green(self, space):
        with self.lock:
            led = self.leds.get(space)
            return bool(self.connected.is_set() and led and led.available and led.valid_until_ms > now_ms())

    def on_disconnect(self):
        with self.lock:
            self.leds.clear()

    def on_instruction(self, topic, payload):
        try:
            led = LedInstruction.model_validate_json(payload)
        except ValidationError:
            return
        if topic != f"{PREFIX}/spaces/{led.space_id}/led/set" or led.valid_until_ms <= now_ms():
            return
        with self.lock:
            previous = self.leds.get(led.space_id)
            if previous and previous.valid_until_ms > led.valid_until_ms:
                return
            self.leds[led.space_id] = led
        if previous is None or (previous.available, previous.reason) != (led.available, led.reason):
            self.log(f"{led.space_id}: {'GREEN' if led.available else 'RED'} ({led.reason})")

    def report(self, message):
        self.publish(f"{PREFIX}/spaces/{message.space_id}/telemetry", message.model_dump_json())

    def tick(self):
        with self.lock:
            expired = [space for space, led in self.leds.items() if led.valid_until_ms <= now_ms()]
            for space in expired:
                del self.leds[space]
            sensors = {} if self.paused else self.sensors.copy()
        for space in expired:
            self.log(f"{space}: RED (LED command expired)")
        if self.connected.is_set():
            for space, state in sensors.items():
                self.report(Telemetry(v=1, event_id=uuid4(), device_id=self.name, space_id=space,
                                      sensor_status=state, observed_at_ms=now_ms()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_connection_options(parser)
    parser.add_argument("--initial", choices=[status.value for status in SensorStatus], default="UNKNOWN")
    args, connection = connection_args(parser, "PARKING_MQTT_PARK_PASSWORD")
    device = ParkSimulator(*connection, initial=args.initial)
    device.start()
    print("Enter P1 EMPTY, P1 OCCUPIED, P1 UNKNOWN, or QUIT.")
    try:
        for line in iter(input, ""):
            if line.strip().upper() == "QUIT":
                break
            try:
                device.set_sensor(*line.strip().upper().split())
            except (ValueError, TypeError):
                print("Use a space P1-P4 and EMPTY, OCCUPIED, or UNKNOWN.")
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        device.stop()


if __name__ == "__main__":
    main()

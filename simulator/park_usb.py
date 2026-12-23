"""Forward standalone PARK P1 readings via USB. Requires pyserial==3.5.

From backend, replace park_sim.py with:
python ../simulator/park_usb.py --serial-port COM7 --env-file .env.mqtt
The standalone board controls its own LEDs.
"""
import argparse
import re
from time import monotonic
from uuid import uuid4

import serial

from mqtt_device import add_connection_options, connection_args, now_ms
from park_sim import ParkSimulator
from app.schemas.mqtt import Telemetry


class UsbPark(ParkSimulator):
    def tick(self):
        # Only new serial samples may refresh telemetry.
        pass

    def forward(self, line):
        match = re.fullmatch(rb"P1: (UNKNOWN|(?:EMPTY|OCCUPIED) \| [0-9]+\.[0-9]+ cm)", line)
        if not match:
            return False
        if self.connected.is_set():
            state = match[1].split()[0].decode("ascii")
            self.report(Telemetry(v=1, event_id=uuid4(), device_id=self.name,
                                  space_id="P1", observed_at_ms=now_ms(), sensor_status=state))
            print(line.decode("ascii"), flush=True)
        return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_connection_options(parser)
    parser.add_argument("--serial-port", required=True)
    args, connection = connection_args(parser, "PARKING_MQTT_PARK_PASSWORD")
    device = UsbPark(*connection)
    with serial.Serial(args.serial_port, 115200, timeout=1) as port:
        port.reset_input_buffer()
        device.start()
        try:
            last_sample = monotonic()
            while True:
                line = port.read_until(size=100)
                if line.endswith(b"\n") and device.forward(line.strip()):
                    last_sample = monotonic()
                if monotonic() - last_sample > 10:
                    raise SystemExit("No fresh P1 readings. Check USB and restart the bridge.")
        finally:
            device.stop()


if __name__ == "__main__":
    try:
        main()
    except serial.SerialException as error:
        raise SystemExit(f"Check the USB port: {error}") from None
    except KeyboardInterrupt:
        pass

"""Read-only monitoring for the local development bench. No capture or movement."""
import asyncio
import re
import json
from contextlib import suppress
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from threading import Lock
from time import monotonic

import httpx
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.config import CAMERA_IDS
from app.services.parking import utcnow

CONFIG = Path(__file__).resolve().parents[2] / ".mqtt-dev" / "monitor.json"
LAN = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
GATE = "gate-01"


class BenchConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entrance: IPv4Address
    exit: IPv4Address
    unloaded_demo: StrictBool = False
    port: str = Field(pattern=r"^COM[1-9][0-9]{0,2}$")

    @model_validator(mode="after")
    def validate_addresses(self):
        if self.entrance == self.exit or not all(
            any(ip in net for net in LAN) for ip in (self.entrance, self.exit)
        ):
            raise ValueError("Use two distinct private LAN addresses")
        return self


def read_gate(port):
    import serial

    link = serial.Serial(port=None, baudrate=115200, timeout=0.35, write_timeout=0.25)
    link.dtr = link.rts = False
    link.port = port
    with link:
        link.reset_input_buffer()
        link.write(b"STATUS\n")
        line = link.read_until(size=64).strip()
    match = re.fullmatch(rb"ENTRANCE: (OPEN|CLOSED) \| EXIT: (OPEN|CLOSED)", line)
    if match:
        return dict(entrance=match[1].decode(), exit=match[2].decode())
    return None


async def camera_ok(client, ip):
    async with client.stream("GET", f"http://{ip}/status", headers={"Connection": "close"}) as response:
        if response.status_code != 200:
            return False
        data = bytearray()
        async for block in response.aiter_bytes(4096):
            data.extend(block)
            if len(data) > 8192:
                return False
        values = json.loads(data)
        return isinstance(values, dict) and all(type(values.get(k)) is int
                                                for k in ("framesize", "quality", "brightness"))


class BenchMonitor:
    def __init__(self, config):
        self.config = config
        self.task = None
        self.lock = Lock()
        self.samples = {}
        self.positions = {}
        self.automation = None

    def record(self, device, result):
        with self.lock:
            if result:
                self.samples[device] = (utcnow(), monotonic(), True)
                if device == GATE:
                    self.positions = result
            else:
                seen, clock, _ = self.samples.get(device, (None, None, False))
                self.samples[device] = (seen, clock, False)

    def apply(self, view):
        # Only the response changes. Never write gate state or fabricate MQTT ACKs.
        with self.lock:
            for device in view.devices:
                if device.id not in (GATE, *CAMERA_IDS.values()):
                    continue
                device.probe = "usb" if device.id == GATE else "http"
                seen, clock, ok = self.samples.get(device.id, (None, None, False))
                device.last_seen_at = seen
                if device.id not in self.samples:
                    device.state = "unknown"
                elif clock is None or monotonic() - clock > 7:
                    device.state = "offline"
                else:
                    device.state = "online" if ok else "stale"
                if device.id == GATE:
                    for gate in view.gates:
                        gate.controller_state = self.positions.get(gate.id) if device.state == "online" else "UNKNOWN"
        view.device_mode = "physical"
        if self.automation is not None:
            view.bench_cycle = self.automation.status
            view.bench_frames = self.automation.readings

    async def poll(self, client, device, address):
        while True:
            try:
                if device == GATE:
                    result = await asyncio.to_thread(read_gate, address)
                else:
                    result = await asyncio.wait_for(camera_ok(client, address), timeout=2)
            except (OSError, ValueError, httpx.HTTPError, TimeoutError):
                result = None
            self.record(device, result)
            await asyncio.sleep(2)

    async def run(self):
        async with httpx.AsyncClient(trust_env=False, timeout=1.5) as client:
            await asyncio.gather(self.poll(client, GATE, self.config.port),
                                 *(self.poll(client, camera, getattr(self.config, direction))
                                   for direction, camera in CAMERA_IDS.items()))

    async def stop(self):
        if self.task is None:
            return
        if self.automation is not None:
            await self.automation.stop()
        self.task.cancel()
        with suppress(asyncio.CancelledError):
            await self.task


def start_monitor(settings):
    if (settings.environment != "development" or not settings.mqtt_enabled
            or settings.dashboard_device_mode == "simulated" or not CONFIG.is_file()):
        return None
    import serial  # Verify the optional physical-bench dependency at startup.

    monitor = BenchMonitor(BenchConfig.model_validate_json(CONFIG.read_bytes()))
    monitor.task = asyncio.create_task(monitor.run())
    return monitor

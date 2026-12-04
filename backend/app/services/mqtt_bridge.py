"""Local Paho transport for telemetry and the durable logical gate queue."""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Lock
from time import monotonic

from pydantic import ValidationError
from sqlalchemy import delete

from app.config import Settings
from app.db.database import BASE_DIR
from app.models import MqttTelemetryReceipt
from app.schemas.mqtt import (
    DEVICES, GATES, PREFIX, SPACES, DeviceConnectivity, DeviceHeartbeat,
    GateAck, GateInstruction, LedInstruction, MqttStatus, Telemetry,
)
from app.services.availability import SensorFreshness, get_availability
from app.services.errors import ParkingError
from app.services.gates import GateService
from app.services.parking import ParkingService, utcnow
from app.services.transaction import reservation_transaction


logger = logging.getLogger(__name__)
INPUTS = {
    **{f"{PREFIX}/spaces/{space}/telemetry": (Telemetry, space) for space in SPACES},
    **{f"{PREFIX}/gates/{gate}/ack": (GateAck, gate) for gate in GATES},
    **{f"{PREFIX}/devices/{device}/status": (DeviceHeartbeat, device) for device in DEVICES},
}


def epoch_ms(value: datetime) -> int:
    return int(value.timestamp() * 1000)


@dataclass
class DeviceState:
    last_seen_at: datetime | None = None
    online_since: datetime | None = None
    deadline: float = 0


class MqttBridge:
    def __init__(self, settings: Settings, session_factory):
        self.settings = settings
        self.session_factory = session_factory
        self.client = None
        self.task = None
        self.stop_event = None
        self._lock = Lock()
        self._connected = False
        self._generation = 0
        self._devices = {device: DeviceState() for device in DEVICES}
        self._messages = Queue(maxsize=256)
        self._next_output = 0.0

    def _connection_changed(self, connected):
        with self._lock:
            self._connected = connected
            self._generation += 1
            for device in self._devices.values():
                device.online_since = None
                device.deadline = 0

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        ok = not reason_code.is_failure
        self._connection_changed(ok)
        if ok:
            client.subscribe([(topic, 1) for topic in INPUTS])
        else:
            logger.warning("MQTT connection was rejected: %s", reason_code)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        self._connection_changed(False)

    def _on_message(self, client, userdata, message):
        if message.retain or message.topic not in INPUTS or len(message.payload) > 1024:
            return
        with self._lock:
            generation = self._generation
        try:
            self._messages.put_nowait((generation, utcnow(), monotonic(), message.topic, message.payload))
        except Full:
            logger.warning("MQTT inbox is full; dropped incoming message")

    def _start_client(self):
        from paho.mqtt import client as mqtt

        with self.session_factory() as db:
            database = db.get_bind().engine.url.database
        if database and database != ":memory:":
            path, default = Path(database).resolve(), (BASE_DIR / "smart_parking.db").resolve()
            if path == default or (path.exists() and default.exists() and path.samefile(default)):
                raise RuntimeError("Development MQTT requires an isolated database")
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="parking-backend-v1", clean_session=True)
        client.username_pw_set(self.settings.mqtt_username, self.settings.mqtt_password.get_secret_value())
        client.reconnect_delay_set(min_delay=1, max_delay=8)
        client.max_queued_messages_set(32)
        client.on_connect, client.on_disconnect, client.on_message = (
            self._on_connect, self._on_disconnect, self._on_message,
        )
        client.connect_async(self.settings.mqtt_host, self.settings.mqtt_port, keepalive=5)
        self.client = client
        client.loop_start()

    async def start(self):
        self.stop_event = asyncio.Event()
        await asyncio.to_thread(self._start_client)
        self.task = asyncio.create_task(self._run(), name="parking-mqtt")

    async def _run(self):
        while not self.stop_event.is_set():
            try:
                await asyncio.to_thread(self.tick)
            except Exception:
                logger.exception("MQTT bridge tick failed")
            try:
                await asyncio.wait_for(self.stop_event.wait(), timeout=0.25)
            except TimeoutError:
                pass

    async def stop(self):
        if self.task is not None:
            self.stop_event.set()
            await self.task
            self.task = None
        if self.client is not None:
            await asyncio.to_thread(self.client.disconnect)
            await asyncio.to_thread(self.client.loop_stop)
            self.client = None
        self._connection_changed(False)

    def _online_locked(self, device: str, now: float) -> bool:
        return self._connected and self._devices[device].deadline > now

    def status(self) -> MqttStatus:
        with self._lock:
            now = monotonic()
            return MqttStatus(enabled=True, broker_connected=self._connected, devices={
                name: DeviceConnectivity(online=self._online_locked(name, now), last_seen_at=state.last_seen_at)
                for name, state in self._devices.items()
            })

    def sensor_freshness(self) -> SensorFreshness:
        with self._lock:
            online = self._online_locked("park-01", monotonic())
            since = self._devices["park-01"].online_since if online else None
        return SensorFreshness(since, utcnow() - timedelta(seconds=self.settings.mqtt_sensor_timeout_seconds))

    def _heartbeat(self, message, received_at, received_clock, generation):
        with self._lock:
            if generation != self._generation:
                return
            state = self._devices[message.device_id]
            state.last_seen_at = received_at
            if not message.online:
                state.deadline = 0
                state.online_since = None
                return
            if state.deadline <= received_clock:
                state.online_since = received_at
            state.deadline = received_clock + self.settings.mqtt_device_timeout_seconds

    def _telemetry(self, message: Telemetry, received_at: datetime):
        observed = datetime.fromtimestamp(message.observed_at_ms / 1000, timezone.utc)
        freshness = self.sensor_freshness()
        # Future readings could otherwise look newer than a later confirmed exit.
        if (freshness.received_since is None or received_at < freshness.received_since
                or not freshness.observed_since <= observed <= received_at):
            return
        event_id = str(message.event_id)
        with self.session_factory() as db, reservation_transaction(db):
            if db.get(MqttTelemetryReceipt, event_id) is not None:
                return
            ParkingService(db, self.settings).update_sensor_in_transaction(
                message.space_id, message.sensor_status, observed, mqtt_received_at=received_at,
            )
            db.add(MqttTelemetryReceipt(event_id=event_id, received_at=received_at))
            db.execute(delete(MqttTelemetryReceipt).where(
                MqttTelemetryReceipt.received_at < received_at - timedelta(minutes=10)
            ))

    def _ack(self, message: GateAck):
        with self.session_factory() as db:
            GateService(db, self.settings).acknowledge(
                str(message.command_id), message.accepted, message.device_id, gate_id=message.gate_id,
            )

    def _drain(self):
        for _ in range(64):
            try:
                generation, received_at, received_clock, topic, payload = self._messages.get_nowait()
            except Empty:
                return
            with self._lock:
                if generation != self._generation or not self._connected:
                    continue
            schema, expected = INPUTS[topic]
            try:
                message = schema.model_validate_json(payload)
                if isinstance(message, Telemetry) and message.space_id == expected:
                    self._telemetry(message, received_at)
                elif isinstance(message, GateAck) and message.gate_id == expected:
                    if self.status().devices["gate-01"].online:
                        self._ack(message)
                elif isinstance(message, DeviceHeartbeat) and message.device_id == expected:
                    self._heartbeat(message, received_at, received_clock, generation)
            except ValidationError:
                logger.debug("Rejected invalid MQTT payload on %s", topic)
            except ParkingError as error:
                logger.debug("Rejected MQTT event on %s: %s", topic, error.code)

    def _publish(self, topic, message):
        if self.client is not None and self.client.is_connected():
            self.client.publish(topic, message.model_dump_json(), qos=1, retain=False)

    def tick(self):
        self._drain()
        tick = monotonic()
        if tick < self._next_output:
            return
        self._next_output = tick + 1.0
        status = self.status()
        with self.session_factory() as db:
            service = GateService(db, self.settings)
            if status.devices["gate-01"].online:
                for gate in GATES:
                    for command in service.pending(gate):
                        created = epoch_ms(command.created_at)
                        expires = epoch_ms(command.expires_at)
                        if expires <= max(created, epoch_ms(utcnow())):
                            continue
                        self._publish(f"{PREFIX}/gates/{gate}/commands", GateInstruction(
                            v=1, command_id=command.id, gate_id=gate, action=command.action,
                            created_at_ms=created, expires_at_ms=expires,
                        ))
            else:
                service.expire_commands()
            if status.devices["park-01"].online:
                for space in get_availability(db, self.sensor_freshness()):
                    if space.id in SPACES:
                        self._publish(f"{PREFIX}/spaces/{space.id}/led/set", LedInstruction(
                            v=1, space_id=space.id, available=space.available, reason=space.reason,
                            valid_until_ms=epoch_ms(utcnow() + timedelta(seconds=3)),
                        ))

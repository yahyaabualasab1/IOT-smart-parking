from datetime import timedelta
from time import monotonic
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.models import GateCommand, MqttTelemetryReceipt, ParkingSession, ParkingSpace
from app.schemas.hardening import GateCommandRequest
from app.schemas.mqtt import PREFIX
from app.services.availability import get_availability
from app.services.errors import ParkingError
from app.services.gates import GateService
from app.services.mqtt_bridge import MqttBridge, epoch_ms
from app.services.parking import ParkingService, utcnow


@pytest.fixture
def bridge(engine):
    settings = Settings(environment="test", mqtt_enabled=True, mqtt_password="synthetic",
                        mqtt_sensor_timeout_seconds=3)
    instance = MqttBridge(settings, sessionmaker(bind=engine))
    instance._connection_changed(True)
    return instance


def send(bridge, path, payload, retain=False):
    import json
    bridge._on_message(None, None, SimpleNamespace(
        payload=json.dumps(payload).encode(), topic=f"{PREFIX}/{path}", retain=retain))
    bridge._drain()


def status(bridge, device, online=True, retain=False):
    send(bridge, f"devices/{device}/status", {"v": 1, "device_id": device, "online": online}, retain)


def telemetry(space="P1", *, at=None, state="EMPTY", event=None):
    return {"v": 1, "device_id": "park-01", "space_id": space, "event_id": str(event or uuid4()),
            "sensor_status": state, "observed_at_ms": epoch_ms(at or utcnow())}


def availability(bridge):
    with bridge.session_factory() as db:
        return {row.id: row for row in get_availability(db, bridge.sensor_freshness())}


def test_validated_telemetry_freshness_and_reservation(bridge):
    status(bridge, "park-01", retain=True)
    send(bridge, "spaces/P1/telemetry", telemetry())
    assert availability(bridge)["P1"].reason == "SENSOR_OFFLINE"
    status(bridge, "park-01")
    assert availability(bridge)["P1"].reason == "SENSOR_STALE"
    send(bridge, "spaces/P1/telemetry", telemetry("P2"))
    send(bridge, "spaces/P1/telemetry", telemetry(state="unsupported"))
    send(bridge, "spaces/P1/telemetry", telemetry(at=utcnow() - timedelta(seconds=5)))
    send(bridge, "spaces/P1/telemetry", telemetry(at=utcnow() + timedelta(seconds=1)))
    send(bridge, "spaces/P1/telemetry", telemetry(), retain=True)
    assert availability(bridge)["P1"].reason == "SENSOR_STALE"
    send(bridge, "spaces/P1/telemetry", telemetry())
    assert availability(bridge)["P1"].available
    with bridge.session_factory() as db:
        service = ParkingService(db, bridge.settings, sensor_freshness=bridge.sensor_freshness)
        assert service.authorize_entry("MQTT123").space_id == "P1"
        with pytest.raises(ParkingError, match="No safely available"):
            service.authorize_entry("MQTT456")
    status(bridge, "park-01", online=False)
    assert availability(bridge)["P1"].reason == "RESERVED"
    assert availability(bridge)["P2"].reason == "SENSOR_OFFLINE"


def test_sensor_event_receipts_survive_restart_and_do_not_apply_reordered_messages(bridge):
    status(bridge, "park-01")
    first = telemetry()
    send(bridge, "spaces/P1/telemetry", first)
    restarted = MqttBridge(bridge.settings, bridge.session_factory)
    restarted._connection_changed(True)
    status(restarted, "park-01")
    send(restarted, "spaces/P1/telemetry", first | {"sensor_status": "OCCUPIED",
                                                    "observed_at_ms": first["observed_at_ms"] + 1})
    send(restarted, "spaces/P1/telemetry", telemetry(at=utcnow() - timedelta(seconds=1), state="OCCUPIED"))
    assert availability(restarted)["P1"].reason == "SENSOR_STALE"
    with restarted.session_factory() as db:
        assert db.get(ParkingSpace, "P1").sensor_status == "EMPTY"
        assert db.scalar(select(func.count()).select_from(MqttTelemetryReceipt)) == 1


def test_heartbeat_timeout_disables_space_even_with_fresh_sensor(bridge):
    status(bridge, "park-01")
    send(bridge, "spaces/P1/telemetry", telemetry())
    bridge._devices["park-01"].deadline = monotonic() - 1
    assert availability(bridge)["P1"].reason == "SENSOR_OFFLINE"
    status(bridge, "park-01")
    assert availability(bridge)["P1"].reason == "SENSOR_STALE"


def test_pending_gate_publish_and_matching_ack_never_confirms_passage(bridge):
    status(bridge, "park-01")
    status(bridge, "gate-01")
    send(bridge, "spaces/P1/telemetry", telemetry())
    with bridge.session_factory() as db:
        service = GateService(db, bridge.settings, sensor_freshness=bridge.sensor_freshness)
        session = service.authorize_entry("MQTT123")
        command = service.issue("entrance", GateCommandRequest(action="OPEN", session_id=session.id,
                                                               idempotency_key="test-open"), "test")
    published = []
    bridge.client = SimpleNamespace(is_connected=lambda: True,
                                    publish=lambda *args, **kw: published.append((args, kw)))
    bridge.tick()
    topic, payload = next(args for args, kw in published if args[0].endswith("/commands"))
    assert topic.endswith("/entrance/commands") and command.id in payload
    assert session.id not in payload and "MQTT123" not in payload
    assert all(options == {"qos": 1, "retain": False} for _, options in published)
    ack = {"v": 1, "device_id": "gate-01", "gate_id": "exit", "command_id": command.id, "accepted": True}
    send(bridge, "gates/exit/ack", ack)
    with bridge.session_factory() as db:
        assert db.get(GateCommand, command.id).status == "PENDING"
    for _ in range(2):
        send(bridge, "gates/entrance/ack", ack | {"gate_id": "entrance"})
    with bridge.session_factory() as db:
        assert db.get(GateCommand, command.id).status == "ACKNOWLEDGED"
        assert db.get(ParkingSession, session.id).entry_at is None


def test_expired_commands_are_never_published_after_reconnect(bridge):
    with bridge.session_factory() as db:
        late = GateService(db, bridge.settings, clock=lambda: utcnow() - timedelta(minutes=2))
        command = late.issue("exit", GateCommandRequest(action="CLOSE", idempotency_key="late"), "test")
    status(bridge, "gate-01")
    sent = []
    bridge.client = SimpleNamespace(is_connected=lambda: True, publish=lambda *args, **kw: sent.append(args))
    bridge.tick()
    assert not sent
    with bridge.session_factory() as db:
        assert db.get(GateCommand, command.id).status == "EXPIRED"

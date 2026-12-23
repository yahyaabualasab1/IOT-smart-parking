"""Read-only views over existing parking, gate, camera and connection evidence."""
from datetime import timedelta

from sqlalchemy import func, select

from app.config import CAMERA_IDS, Role
from app.models import CameraCapture, Gate, GateCommand, ParkingSession, ParkingSpace, Vehicle
from app.models.parking_session import OPEN_SESSION_STATUSES
from app.schemas.dashboard import (
    Activity, DashboardDevice, DashboardGate, DashboardOverview, DashboardSession, DashboardSpace, GateEvent,
)
from app.schemas.parking import ParkingSessionResponse
from app.services.availability import get_availability
from app.services.parking import utcnow
from app.time import as_utc


def _gates(db, details):
    now = utcnow()
    result = []
    for gate in db.scalars(select(Gate).order_by(Gate.id)):
        view = DashboardGate(id=gate.id, logical_state=gate.logical_state)
        if details:
            base = select(GateCommand).where(GateCommand.gate_id == gate.id)
            last = db.scalar(base.order_by(GateCommand.created_at.desc()).limit(1))
            pending = db.scalar(base.where(GateCommand.status == "PENDING",
                                           GateCommand.expires_at > now).limit(1))
            ack = db.scalar(base.where(GateCommand.acknowledged_at.is_not(None))
                            .order_by(GateCommand.acknowledged_at.desc()).limit(1))
            if pending:
                view.pending = GateEvent(action=pending.action, status=pending.status, at=as_utc(pending.created_at),
                                         expires_at=as_utc(pending.expires_at))
            if ack:
                view.acknowledgement = GateEvent(action=ack.action, status=ack.status, at=as_utc(ack.acknowledged_at))
            dates = [as_utc(value) for value in (last.created_at if last else None,
                                                 ack.acknowledged_at if ack else None) if value]
            view.updated_at = max(dates, default=None)
        result.append(view)
    return result


def _devices(db, bridge, settings):
    mqtt = bridge.status() if bridge is not None else None
    result = [DashboardDevice(id="backend", state="online", evidence="service"),
              DashboardDevice(id="broker", state=("online" if mqtt.broker_connected else "offline")
                              if mqtt is not None else "unknown", evidence="broker")]
    stale_before = utcnow() - timedelta(seconds=settings.mqtt_device_timeout_seconds)
    for device in ("park-01", "gate-01"):
        observed = mqtt.devices[device] if mqtt is not None else None
        last_seen = (as_utc(observed.last_seen_at) if observed and observed.last_seen_at else None)
        state = "unknown"
        if mqtt is not None:
            if not mqtt.broker_connected:
                state = "offline"
            elif observed.online:
                state = "online"
            elif last_seen is not None:
                state = "stale" if last_seen <= stale_before else "offline"
        result.append(DashboardDevice(id=device, state=state, last_seen_at=last_seen, evidence="heartbeat"))
    for camera in CAMERA_IDS.values():
        timestamp = db.scalar(select(func.max(CameraCapture.captured_at)).where(CameraCapture.camera_id == camera))
        result.append(DashboardDevice(id=camera, state="unknown", evidence="capture",
                                      last_seen_at=as_utc(timestamp) if timestamp else None))
    return result


def _activity(db, spaces):
    visible = []
    for name, column in (("Space reserved", ParkingSession.authorized_at),
                         ("Entry confirmed", ParkingSession.entry_at),
                         ("Exit confirmed", ParkingSession.exit_at)):
        rows = db.execute(select(ParkingSession, Vehicle.plate_number, column)
                          .join(Vehicle).where(column.is_not(None)).order_by(column.desc()).limit(8))
        visible.extend(Activity(id=f"{name}:{session.id}", kind=name, subject=plate,
                                detail=session.space_id, at=as_utc(at)) for session, plate, at in rows)
    cameras = {camera_id: f"{direction.capitalize()} camera" for direction, camera_id in CAMERA_IDS.items()}
    for row in db.scalars(select(CameraCapture).order_by(CameraCapture.captured_at.desc()).limit(8)):
        visible.append(Activity(id=f"capture:{row.id}", kind="Image received",
                                subject=cameras.get(row.camera_id, row.camera_id), at=as_utc(row.captured_at)))
    for row in db.scalars(select(GateCommand).where(GateCommand.gate_id == "exit", GateCommand.action == "OPEN")
                          .order_by(GateCommand.created_at.desc()).limit(8)):
        visible.append(Activity(id=f"exit-open:{row.id}", kind="Exit authorized",
                                subject="Exit gate", at=as_utc(row.created_at)))
    recognized = db.execute(
        select(GateCommand, Vehicle.plate_number, CameraCapture.captured_at)
        .join(ParkingSession, GateCommand.session_id == ParkingSession.id)
        .join(Vehicle, ParkingSession.vehicle_id == Vehicle.id)
        .join(CameraCapture, GateCommand.idempotency_key == ("camera:" + CameraCapture.id))
        .where(GateCommand.action == "OPEN", GateCommand.actor == CameraCapture.camera_id,
               CameraCapture.camera_id.in_(CAMERA_IDS.values()))
        .order_by(CameraCapture.captured_at.desc()).limit(8)
    )
    visible.extend(Activity(id=f"recognition:{command.id}", kind="Vehicle recognized",
                            subject=plate, detail=cameras[command.actor], at=as_utc(at))
                   for command, plate, at in recognized)
    for space in spaces:
        if space.last_seen_at:
            state = space.sensor_status.lower()
            visible.append(Activity(id=f"sensor:{space.id}", kind=f"Sensor reported {state}",
                                    subject=space.id, at=space.last_seen_at))
    return sorted(visible, key=lambda event: (event.at, event.id), reverse=True)[:10]


def overview(db, bridge, settings, role, monitor=None):
    by_space = {}
    for session, plate in db.execute(select(ParkingSession, Vehicle.plate_number).join(Vehicle)
                                     .where(ParkingSession.status.in_(OPEN_SESSION_STATUSES))):
        by_space[session.space_id] = DashboardSession(
            **ParkingSessionResponse.model_validate(session).model_dump(), plate_number=plate,
        )
    freshness = bridge.sensor_freshness() if bridge is not None else None
    spaces = []
    for space in get_availability(db, freshness):
        if space.available:
            status = "AVAILABLE"
        elif space.operational_status != "ACTIVE":
            status = "BLOCKED"
        elif (space.sensor_status == "OCCUPIED"
              and (freshness is None or freshness.problem(db.get(ParkingSpace, space.id)) is None)):
            status = "OCCUPIED"
        elif space.reserved:
            status = "RESERVED"
        else:
            status = "BLOCKED"
        spaces.append(DashboardSpace(**space.model_dump(), logical_status=status, session=by_space.get(space.id)))
    details = role in (Role.ADMIN, Role.OPERATOR)
    view = DashboardOverview(spaces=spaces, gates=_gates(db, details), devices=_devices(db, bridge, settings),
                             activity=_activity(db, spaces), active_sessions=len(by_space),
                             gate_details_allowed=details, environment=settings.environment,
                             tiered_ils=settings.tiered_ils, device_mode=settings.dashboard_device_mode)
    if monitor is not None:
        monitor.apply(view)
    return view

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import exists, false, func, or_, select
from sqlalchemy.orm import Session

from app.models import ParkingSession, ParkingSpace, SessionStatus
from app.models.parking_session import OPEN_SESSION_STATUSES
from app.schemas.workflow import AvailabilityResponse
from app.time import as_utc


@dataclass(frozen=True)
class SensorFreshness:
    received_since: datetime | None
    observed_since: datetime

    def sql(self):
        if self.received_since is None:
            return false()
        return (ParkingSpace.mqtt_received_at >= self.received_since) & (
            ParkingSpace.last_seen_at >= self.observed_since
        )

    def problem(self, space: ParkingSpace) -> str | None:
        if self.received_since is None:
            return "SENSOR_OFFLINE"
        if (space.mqtt_received_at is None or space.last_seen_at is None
                or as_utc(space.mqtt_received_at) < self.received_since
                or as_utc(space.last_seen_at) < self.observed_since):
            return "SENSOR_STALE"
        return None


def reserved_expression():
    return exists(select(ParkingSession.id).where(
        ParkingSession.space_id == ParkingSpace.id,
        ParkingSession.status.in_(OPEN_SESSION_STATUSES),
    ))


def last_exit_expression():
    return select(func.max(ParkingSession.exit_at)).where(
        ParkingSession.space_id == ParkingSpace.id,
        ParkingSession.status == SessionStatus.COMPLETED,
    ).correlate(ParkingSpace).scalar_subquery()


def available_space_query(freshness: SensorFreshness | None = None):
    last_exit = last_exit_expression()
    query = select(ParkingSpace).where(
        ParkingSpace.sensor_status == "EMPTY",
        ParkingSpace.operational_status == "ACTIVE",
        ~reserved_expression(),
        or_(last_exit.is_(None), ParkingSpace.last_seen_at > last_exit),
    ).order_by(ParkingSpace.id)
    return query if freshness is None else query.where(freshness.sql())


def get_availability(db: Session, freshness: SensorFreshness | None = None) -> list[AvailabilityResponse]:
    # One SELECT gives a consistent snapshot of physical and logical state.
    rows = db.execute(select(ParkingSpace, reserved_expression(), last_exit_expression()).order_by(ParkingSpace.id))
    result = []
    for space, reserved, last_exit in rows:
        freshness_problem = freshness.problem(space) if freshness is not None else None
        if space.operational_status != "ACTIVE":
            reason = "OPERATIONALLY_UNAVAILABLE"
        elif reserved:
            reason = "RESERVED"
        elif freshness_problem:
            reason = freshness_problem
        elif space.sensor_status != "EMPTY":
            reason = "SENSOR_" + space.sensor_status
        elif last_exit is not None and (space.last_seen_at is None or as_utc(space.last_seen_at) <= as_utc(last_exit)):
            reason = "AWAITING_EMPTY_CONFIRMATION"
        else:
            reason = "AVAILABLE"
        result.append(AvailabilityResponse(
            id=space.id, sensor_status=space.sensor_status,
            operational_status=space.operational_status, reserved=reserved,
            available=reason == "AVAILABLE", reason=reason, last_seen_at=space.last_seen_at,
        ))
    return result

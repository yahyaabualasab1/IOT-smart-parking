from datetime import datetime, timedelta, timezone
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import ParkingSession, ParkingSpace, SessionStatus, Vehicle
from app.models.parking_session import OPEN_SESSION_STATUSES
from app.models.vehicle import normalize_plate
from app.schemas.parking import ParkingSessionResponse
from app.schemas.workflow import SensorStatus
from app.services.availability import SensorFreshness, available_space_query, get_availability
from app.services.errors import ParkingError
from app.services.pricing import PricingPolicy
from app.services.transaction import reservation_transaction
from app.time import as_utc


def utcnow():
    return datetime.now(timezone.utc)


class ParkingService:
    def __init__(self, db: Session, settings: Settings, clock: Callable[[], datetime] = utcnow,
                 *, sensor_freshness: Callable[[], SensorFreshness] | None = None):
        self.db = db
        self.settings = settings
        self.clock = clock
        self.sensor_freshness = sensor_freshness
        self.pricing = PricingPolicy(settings.hourly_rate, settings.grace_seconds, tiered_ils=settings.tiered_ils)

    def _now(self):
        return as_utc(self.clock())

    def _plate(self, plate):
        try:
            return normalize_plate(plate)
        except ValueError as error:
            raise ParkingError("INVALID_PLATE", str(error), 422) from error

    def _response(self, session):
        self.db.flush()
        return ParkingSessionResponse.model_validate(session)

    def _expired(self, session, now):
        return session.status == SessionStatus.PENDING_ENTRY and now >= (
            as_utc(session.authorized_at) + timedelta(seconds=self.settings.pending_entry_timeout_seconds)
        )

    def _reject_expired(self, session, now):
        if self._expired(session, now):
            session.status = SessionStatus.EXCEPTION
            session.exception_at = now
            raise ParkingError("ENTRY_TIMEOUT", "Entry authorization expired; session requires reconciliation",
                               preserve_changes=True)

    def _session_for_passage(self, session_id, plate):
        session = self.db.get(ParkingSession, session_id)
        if session is None:
            raise ParkingError("SESSION_NOT_FOUND", "Parking session not found", 404)
        if session.vehicle.plate_number != plate:
            raise ParkingError("PLATE_MISMATCH", "Plate does not match this parking session")
        return session

    def authorize_entry(self, plate: str):
        plate = self._plate(plate)
        with reservation_transaction(self.db):
            return self.authorize_entry_in_transaction(plate)

    def authorize_entry_in_transaction(self, plate: str):
        now = self._now()
        vehicle = self.db.scalar(select(Vehicle).where(Vehicle.plate_number == plate))
        if vehicle is not None:
            existing = self.db.scalar(select(ParkingSession).where(
                ParkingSession.vehicle_id == vehicle.id,
                ParkingSession.status.in_(OPEN_SESSION_STATUSES),
            ))
            if existing is not None:
                self._reject_expired(existing, now)
                raise ParkingError("OPEN_SESSION_EXISTS", "Vehicle already has an open parking session")
        freshness = self.sensor_freshness() if self.sensor_freshness is not None else None
        space = self.db.scalar(available_space_query(freshness).limit(1))
        if space is None:
            raise ParkingError("PARKING_FULL", "No safely available parking space")
        if vehicle is None:
            vehicle = Vehicle(plate_number=plate)
            self.db.add(vehicle)
            self.db.flush()
        session = ParkingSession(vehicle_id=vehicle.id, space_id=space.id,
                                 status=SessionStatus.PENDING_ENTRY, authorized_at=now)
        self.db.add(session)
        return self._response(session)

    def confirm_entry(self, session_id: str, plate: str):
        plate = self._plate(plate)
        with reservation_transaction(self.db):
            session = self._session_for_passage(session_id, plate)
            now = self._now()
            # A retry always refers to this original session, even after later visits.
            if session.entry_at is not None and session.status in (
                SessionStatus.ACTIVE, SessionStatus.PENDING_EXIT, SessionStatus.COMPLETED
            ):
                return self._response(session)
            self._reject_expired(session, now)
            if session.status != SessionStatus.PENDING_ENTRY:
                raise ParkingError("INVALID_SESSION_STATE", "Session is not awaiting entry passage")
            if now < as_utc(session.authorized_at):
                session.status = SessionStatus.EXCEPTION
                session.exception_at = now
                raise ParkingError("CLOCK_ERROR", "Passage precedes authorization; reconciliation required", preserve_changes=True)
            session.entry_at = now
            session.status = SessionStatus.ACTIVE
            return self._response(session)

    def authorize_exit(self, plate: str):
        plate = self._plate(plate)
        with reservation_transaction(self.db):
            return self.authorize_exit_in_transaction(plate)

    def authorize_exit_in_transaction(self, plate: str):
        vehicle = self.db.scalar(select(Vehicle).where(Vehicle.plate_number == plate))
        if vehicle is None:
            raise ParkingError("VEHICLE_NOT_FOUND", "Vehicle not found", 404)
        session = self.db.scalar(select(ParkingSession).where(
            ParkingSession.vehicle_id == vehicle.id,
            ParkingSession.status.in_(OPEN_SESSION_STATUSES),
        ))
        if session is None:
            raise ParkingError("NO_ACTIVE_SESSION", "Vehicle has no active parking session")
        self._reject_expired(session, self._now())
        if session.status not in (SessionStatus.ACTIVE, SessionStatus.PENDING_EXIT):
            raise ParkingError("INVALID_SESSION_STATE", "Vehicle has not confirmed entry or requires reconciliation")
        if session.entry_at is None:
            session.status = SessionStatus.EXCEPTION
            session.exception_at = self._now()
            raise ParkingError("MISSING_ENTRY_TIME", "Session has no entry time; reconciliation required", preserve_changes=True)
        session.status = SessionStatus.PENDING_EXIT
        return self._response(session)

    def confirm_exit(self, session_id: str, plate: str):
        plate = self._plate(plate)
        with reservation_transaction(self.db):
            session = self._session_for_passage(session_id, plate)
            if session.status == SessionStatus.COMPLETED and session.exit_at is not None:
                return self._response(session)
            if session.status != SessionStatus.PENDING_EXIT:
                raise ParkingError("INVALID_SESSION_STATE", "Session is not awaiting exit passage")
            now = self._now()
            if session.entry_at is None or now < as_utc(session.entry_at):
                session.status = SessionStatus.EXCEPTION
                session.exception_at = now
                raise ParkingError("INVALID_ENTRY_TIME", "Entry time is missing or in the future; reconciliation required", preserve_changes=True)
            elapsed = now - as_utc(session.entry_at)
            duration = int(elapsed.total_seconds())
            session.exit_at = now
            session.parking_duration = duration
            # Preserve whole seconds in history, but charge even a fractional second over the hour.
            billable = duration + int(self.pricing.tiered_ils and elapsed.microseconds > 0)
            session.fee = self.pricing.calculate(billable)
            session.status = SessionStatus.COMPLETED
            return self._response(session)

    def expire_pending_entries(self):
        with reservation_transaction(self.db):
            now = self._now()
            sessions = self.db.scalars(select(ParkingSession).where(
                ParkingSession.status == SessionStatus.PENDING_ENTRY
            ).order_by(ParkingSession.id)).all()
            expired = []
            for session in sessions:
                if self._expired(session, now):
                    session.status = SessionStatus.EXCEPTION
                    session.exception_at = now
                    expired.append(self._response(session))
            return expired

    def update_sensor(self, space_id: str, status: SensorStatus):
        try:
            status = SensorStatus(status)
        except ValueError as error:
            raise ParkingError("INVALID_SENSOR_STATE", "Sensor must be EMPTY, OCCUPIED or UNKNOWN", 422) from error
        with reservation_transaction(self.db):
            space = self.update_sensor_in_transaction(space_id, status, self._now())
            self.db.flush()
            freshness = self.sensor_freshness() if self.sensor_freshness is not None else None
            return next(item for item in get_availability(self.db, freshness) if item.id == space.id)

    def update_sensor_in_transaction(self, space_id: str, status: SensorStatus, observed_at: datetime,
                                     *, mqtt_received_at: datetime | None = None) -> ParkingSpace:
        space = self.db.get(ParkingSpace, space_id.upper())
        if space is None:
            raise ParkingError("SPACE_NOT_FOUND", "Parking space not found", 404)
        if space.last_seen_at is not None:
            previous = as_utc(space.last_seen_at)
            if observed_at < previous or (mqtt_received_at is not None and observed_at == previous):
                raise ParkingError("STALE_SENSOR_EVENT", "Sensor clock precedes or repeats its latest observation")
        space.sensor_status = status.value
        space.last_seen_at = observed_at
        space.mqtt_received_at = mqtt_received_at
        return space

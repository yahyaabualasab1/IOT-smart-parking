from datetime import datetime, timezone
from decimal import Decimal
from itertools import product

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import ParkingSession, ParkingSpace, SessionStatus, Vehicle
from app.models.parking_session import OPEN_SESSION_STATUSES


def vehicle(db, plate="ab-123"):
    item = Vehicle(plate_number=plate)
    db.add(item)
    db.commit()
    return item


def test_defaults_relationships_and_normalization(db):
    car = vehicle(db, " ab- 123\t")
    session = ParkingSession(vehicle=car, space=db.get(ParkingSpace, "P1"))
    db.add(session)
    db.commit()
    assert car.plate_number == "AB123"
    assert car.created_at is not None
    assert len(session.id) == 36
    assert session.status == SessionStatus.PENDING_ENTRY
    assert session.authorized_at is not None
    assert session.entry_at is session.exit_at is session.parking_duration is session.fee is None
    assert car.sessions == [session]
    assert session.space.sessions == [session]
    assert session.space.sensor_status == "UNKNOWN"


@pytest.mark.parametrize("plate", ["", "---", "hello!", "A" * 21])
def test_invalid_plate_rejected(plate):
    with pytest.raises(ValueError):
        Vehicle(plate_number=plate)


def test_normalized_plate_unique(db):
    vehicle(db, "ab-123")
    db.add(Vehicle(plate_number=" AB123 "))
    with pytest.raises(IntegrityError):
        db.commit()


@pytest.mark.parametrize("plate", ["lower", "AB-123", " A123", "", "ABC!", "A" * 21])
def test_raw_sql_cannot_bypass_plate_normalization(db, plate):
    with pytest.raises(IntegrityError):
        db.execute(text("INSERT INTO vehicles (plate_number, created_at) VALUES (:plate, CURRENT_TIMESTAMP)"), {"plate": plate})


@pytest.mark.parametrize("first,second", list(product(OPEN_SESSION_STATUSES, repeat=2)))
@pytest.mark.parametrize("conflict", ["vehicle", "space"])
def test_all_open_state_combinations_are_exclusive(db, first, second, conflict):
    car1 = vehicle(db, "CAR1")
    car2 = vehicle(db, "CAR2")
    db.add(ParkingSession(vehicle_id=car1.id, space_id="P1", status=first))
    db.commit()
    db.add(ParkingSession(vehicle_id=car1.id if conflict == "vehicle" else car2.id,
                          space_id="P2" if conflict == "vehicle" else "P1", status=second))
    with pytest.raises(IntegrityError):
        db.commit()


@pytest.mark.parametrize("state", [SessionStatus.COMPLETED, SessionStatus.CANCELLED])
def test_closed_sessions_release_vehicle_and_space(db, state):
    car = vehicle(db)
    old = ParkingSession(vehicle_id=car.id, space_id="P1")
    db.add(old)
    db.commit()
    old.status = state
    db.commit()
    db.add(ParkingSession(vehicle_id=car.id, space_id="P1"))
    db.commit()
    assert len(car.sessions) == 2


def test_update_to_open_cannot_bypass_constraint(db):
    car = vehicle(db)
    db.add(ParkingSession(vehicle_id=car.id, space_id="P1"))
    old = ParkingSession(vehicle_id=car.id, space_id="P1", status=SessionStatus.COMPLETED)
    db.add(old)
    db.commit()
    old.status = SessionStatus.EXCEPTION
    with pytest.raises(IntegrityError):
        db.commit()


@pytest.mark.parametrize("vehicle_id,space_id", [(999, "P1"), (1, "P9")])
def test_foreign_keys_enforced(db, vehicle_id, space_id):
    vehicle(db)
    db.add(ParkingSession(vehicle_id=vehicle_id, space_id=space_id))
    with pytest.raises(IntegrityError):
        db.commit()


@pytest.mark.parametrize("parent", ["vehicle", "space"])
def test_referenced_parent_cannot_be_deleted(db, parent):
    car = vehicle(db)
    session = ParkingSession(vehicle_id=car.id, space_id="P1")
    db.add(session)
    db.commit()
    db.delete(car if parent == "vehicle" else db.get(ParkingSpace, "P1"))
    with pytest.raises(IntegrityError):
        db.commit()


def test_raw_sql_constraints_and_unique_session_id(db):
    car = vehicle(db)
    db.add(ParkingSession(id="fixed-id", vehicle_id=car.id, space_id="P1", status=SessionStatus.COMPLETED))
    db.commit()
    db.add(ParkingSession(id="fixed-id", vehicle_id=car.id, space_id="P2"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    for status, duration, fee in [("INVALID", None, None), ("ACTIVE", -1, None), ("ACTIVE", None, -1)]:
        with pytest.raises(IntegrityError):
            db.execute(text("INSERT INTO parking_sessions (id, vehicle_id, space_id, status, authorized_at, parking_duration, fee) VALUES ('bad', :vehicle, 'P1', :status, CURRENT_TIMESTAMP, :duration, :fee)"),
                       {"vehicle": car.id, "status": status, "duration": duration, "fee": fee})
        db.rollback()


def test_completed_session_details(db):
    car = vehicle(db)
    now = datetime.now(timezone.utc)
    session = ParkingSession(vehicle_id=car.id, space_id="P1", status=SessionStatus.COMPLETED,
                             entry_at=now, exit_at=now, parking_duration=60, fee=Decimal("2.50"))
    db.add(session)
    db.commit()
    db.refresh(session)
    assert session.parking_duration == 60
    assert session.fee == Decimal("2.50")

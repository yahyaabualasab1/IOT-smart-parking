from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from threading import Barrier

from fastapi import Depends
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.api.workflows import get_service
from app.config import Settings
from app.db.database import get_db
from app.main import create_app
from app.models import ParkingSession, ParkingSpace, SessionStatus, Vehicle
from app.services.errors import ParkingError
from app.services.parking import ParkingService
from app.services.pricing import PricingPolicy
from app.security import get_principal, Principal
from app.config import Role


class Clock:
    def __init__(self):
        self.now = datetime(2030, 1, 1, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, seconds=1):
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def dev_app(engine, clock):
    app = create_app(Settings(environment="development", hourly_rate=Decimal("12"), grace_seconds=60, timeout_worker_enabled=False))
    app.dependency_overrides[get_principal] = lambda: Principal("test-admin", Role.ADMIN)

    def override_db():
        with Session(engine) as db:
            yield db

    def service(db: Session = Depends(get_db)):
        return ParkingService(db, app.state.settings, clock)

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_service] = service
    return app


@pytest.fixture
def dev_client(dev_app):
    with TestClient(dev_app) as client:
        yield client


def sensor(client, state="EMPTY", space="P1"):
    response = client.put(f"/api/v1/simulate/spaces/{space}/sensor", json={"sensor_status": state})
    assert response.status_code == 200, response.text
    return response.json()


def authorize(client, plate="ab-123", simulate=False):
    path = "/simulate/entry/arrival" if simulate else "/entry/authorize"
    response = client.post("/api/v1" + path, json={"plate_number": plate})
    assert response.status_code == 201, response.text
    return response.json()


def passage(client, session, direction="entry", plate="AB123", simulate=False):
    path = f"/simulate/{direction}/passage" if simulate else f"/{direction}/confirm"
    return client.post("/api/v1" + path, json={"session_id": session["id"], "plate_number": plate})


def exit_authorize(client, plate="AB123", simulate=False):
    path = "/simulate/exit/arrival" if simulate else "/exit/authorize"
    return client.post("/api/v1" + path, json={"plate_number": plate})


def availability(client, space="P1"):
    response = client.get("/api/v1/parking/availability")
    assert response.status_code == 200
    return next(item for item in response.json() if item["id"] == space)


def assert_error(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code
    assert set(response.json()["error"]) == {"code", "message", "details"}


def test_successful_entry_and_exit_pricing_and_fresh_empty_confirmation(dev_client, clock):
    sensor(dev_client)
    session = authorize(dev_client)
    assert session["status"] == "PENDING_ENTRY"
    assert session["entry_at"] is None
    assert availability(dev_client)["reason"] == "RESERVED"
    clock.advance(10)
    entered = passage(dev_client, session).json()
    assert entered["status"] == "ACTIVE" and entered["entry_at"]
    assert entered["exit_at"] is None
    sensor(dev_client, "OCCUPIED")
    clock.advance(3660)
    exiting = exit_authorize(dev_client)
    assert exiting.status_code == 200 and exiting.json()["status"] == "PENDING_EXIT"
    assert exiting.json()["exit_at"] is None
    assert availability(dev_client)["reserved"]
    response = passage(dev_client, session, "exit")
    assert response.status_code == 200
    completed = response.json()
    assert completed["status"] == "COMPLETED"
    assert completed["parking_duration"] == 3660
    assert completed["fee"] == "12.00"
    assert availability(dev_client)["reason"] == "SENSOR_OCCUPIED"
    assert not availability(dev_client)["available"]
    clock.advance()
    assert sensor(dev_client)["available"]
    assert authorize(dev_client, "NEW456")["space_id"] == "P1"


def test_stale_empty_from_before_exit_never_releases_space(dev_client, clock):
    sensor(dev_client)
    session = authorize(dev_client)
    passage(dev_client, session)
    clock.advance(60)
    exit_authorize(dev_client)
    passage(dev_client, session, "exit")
    assert availability(dev_client)["reason"] == "AWAITING_EMPTY_CONFIRMATION"
    assert_error(dev_client.post("/api/v1/entry/authorize", json={"plate_number": "NEXT"}), 409, "PARKING_FULL")
    # A sensor event at the exact exit timestamp is ambiguous; require later evidence.
    assert not sensor(dev_client)["available"]
    clock.advance()
    assert sensor(dev_client)["available"]


def test_empty_sensor_before_exit_confirmation_does_not_release_reservation(dev_client, clock):
    sensor(dev_client)
    session = authorize(dev_client)
    passage(dev_client, session)
    exit_authorize(dev_client)
    clock.advance(10)
    assert sensor(dev_client)["reason"] == "RESERVED"
    clock.advance()
    passage(dev_client, session, "exit")
    assert not availability(dev_client)["available"]
    clock.advance()
    assert sensor(dev_client)["available"]


@pytest.mark.parametrize("state", ["UNKNOWN", "OCCUPIED"])
def test_unsafe_sensor_states_never_assigned(dev_client, state, engine):
    sensor(dev_client, state)
    response = dev_client.post("/api/v1/entry/authorize", json={"plate_number": "CAR1"})
    assert_error(response, 409, "PARKING_FULL")
    assert not any(row["available"] for row in dev_client.get("/api/v1/parking/availability").json())
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(Vehicle)) == 0
        assert db.scalar(select(func.count()).select_from(ParkingSession)) == 0


def test_inactive_empty_space_never_assigned(dev_client, engine):
    sensor(dev_client)
    with Session(engine) as db:
        db.get(ParkingSpace, "P1").operational_status = "MAINTENANCE"
        db.commit()
    assert availability(dev_client)["reason"] == "OPERATIONALLY_UNAVAILABLE"
    assert_error(dev_client.post("/api/v1/entry/authorize", json={"plate_number": "CAR1"}), 409, "PARKING_FULL")


def test_four_reservations_fill_lot_even_with_empty_sensors(dev_client):
    for n in range(1, 5):
        sensor(dev_client, space=f"P{n}")
    sessions = [authorize(dev_client, f"CAR{n}") for n in range(1, 5)]
    assert {s["space_id"] for s in sessions} == {f"P{n}" for n in range(1, 5)}
    assert_error(dev_client.post("/api/v1/entry/authorize", json={"plate_number": "CAR5"}), 409, "PARKING_FULL")
    assert all(row["reason"] == "RESERVED" for row in dev_client.get("/api/v1/parking/availability").json())


def test_duplicate_vehicle_entry_normalizes_plate(dev_client):
    sensor(dev_client)
    sensor(dev_client, space="P2")
    authorize(dev_client, " AB-123 ")
    assert_error(dev_client.post("/api/v1/entry/authorize", json={"plate_number": "a b123"}), 409, "OPEN_SESSION_EXISTS")
    assert len(dev_client.get("/api/v1/vehicles").json()) == 1
    assert len(dev_client.get("/api/v1/sessions").json()) == 1


@pytest.mark.parametrize("stage", ["pending", "active", "pending_exit", "exception"])
def test_every_open_state_prevents_reentry(dev_client, engine, stage):
    sensor(dev_client)
    sensor(dev_client, space="P2")
    session = authorize(dev_client)
    if stage in ("active", "pending_exit"):
        passage(dev_client, session)
    if stage == "pending_exit":
        exit_authorize(dev_client)
    if stage == "exception":
        with Session(engine) as db:
            db.get(ParkingSession, session["id"]).status = SessionStatus.EXCEPTION
            db.commit()
    assert_error(dev_client.post("/api/v1/entry/authorize", json={"plate_number": "AB123"}), 409, "OPEN_SESSION_EXISTS")


def test_passage_retries_preserve_times_fee_and_later_session(dev_client, clock):
    sensor(dev_client)
    session = authorize(dev_client)
    entered = passage(dev_client, session).json()
    clock.advance(100)
    assert passage(dev_client, session).json() == entered
    assert exit_authorize(dev_client).json()["status"] == "PENDING_EXIT"
    assert exit_authorize(dev_client).json()["status"] == "PENDING_EXIT"
    assert passage(dev_client, session).json()["status"] == "PENDING_EXIT"
    completed = passage(dev_client, session, "exit").json()
    clock.advance(100)
    assert passage(dev_client, session, "exit").json() == completed
    assert passage(dev_client, session).json() == completed
    clock.advance()
    sensor(dev_client)
    later = authorize(dev_client)
    assert later["id"] != session["id"]
    assert passage(dev_client, session, "exit").json() == completed
    assert dev_client.get(f"/api/v1/sessions/{later['id']}").json()["status"] == "PENDING_ENTRY"


def test_unknown_and_wrong_plates_do_not_mutate_sessions(dev_client):
    assert_error(exit_authorize(dev_client, "UNKNOWN"), 404, "VEHICLE_NOT_FOUND")
    sensor(dev_client)
    session = authorize(dev_client)
    assert_error(passage(dev_client, session, plate="WRONG"), 409, "PLATE_MISMATCH")
    assert_error(passage(dev_client, {"id": "missing"}), 404, "SESSION_NOT_FOUND")
    assert_error(exit_authorize(dev_client), 409, "INVALID_SESSION_STATE")
    assert_error(passage(dev_client, session, "exit"), 409, "INVALID_SESSION_STATE")
    assert dev_client.get(f"/api/v1/sessions/{session['id']}").json() == session


def test_exit_requires_authorization(dev_client):
    sensor(dev_client)
    session = authorize(dev_client)
    passage(dev_client, session)
    assert_error(passage(dev_client, session, "exit"), 409, "INVALID_SESSION_STATE")
    assert_error(passage(dev_client, session, "exit", plate="WRONG"), 409, "PLATE_MISMATCH")


@pytest.mark.parametrize("operation", ["entry_passage", "entry_authorize", "exit_authorize", "sweep"])
def test_expired_entry_becomes_exception_and_stays_reserved(dev_client, clock, operation):
    sensor(dev_client)
    session = authorize(dev_client)
    clock.advance(300)
    if operation == "sweep":
        response = dev_client.post("/api/v1/parking/expire-pending-entries")
        assert response.status_code == 200
        assert [s["id"] for s in response.json()] == [session["id"]]
        assert dev_client.post("/api/v1/parking/expire-pending-entries").json() == []
    else:
        response = (passage(dev_client, session) if operation == "entry_passage" else
                    dev_client.post("/api/v1/entry/authorize", json={"plate_number": "AB123"}) if operation == "entry_authorize" else
                    exit_authorize(dev_client))
        assert_error(response, 409, "ENTRY_TIMEOUT")
    saved = dev_client.get(f"/api/v1/sessions/{session['id']}").json()
    assert saved["status"] == "EXCEPTION" and saved["entry_at"] is None
    clock.advance()
    assert sensor(dev_client)["reason"] == "RESERVED"
    assert_error(passage(dev_client, session), 409, "INVALID_SESSION_STATE")
    assert_error(dev_client.post("/api/v1/entry/authorize", json={"plate_number": "NEXT"}), 409, "PARKING_FULL")


def test_timeout_sweep_leaves_recent_and_active_sessions_unchanged(dev_client, clock):
    sensor(dev_client)
    sensor(dev_client, space="P2")
    first = authorize(dev_client)
    passage(dev_client, first)
    clock.advance(299)
    second = authorize(dev_client, "CAR2")
    clock.advance(1)
    assert dev_client.post("/api/v1/parking/expire-pending-entries").json() == []
    assert dev_client.get(f"/api/v1/sessions/{first['id']}").json()["status"] == "ACTIVE"
    assert dev_client.get(f"/api/v1/sessions/{second['id']}").json()["status"] == "PENDING_ENTRY"


def test_missing_entry_time_keeps_resource_in_exception(dev_client, engine):
    sensor(dev_client)
    session = authorize(dev_client)
    with Session(engine) as db:
        db.get(ParkingSession, session["id"]).status = SessionStatus.ACTIVE
        db.commit()
    assert_error(exit_authorize(dev_client), 409, "MISSING_ENTRY_TIME")
    assert dev_client.get(f"/api/v1/sessions/{session['id']}").json()["status"] == "EXCEPTION"
    assert availability(dev_client)["reserved"]


def test_clock_regression_moves_session_to_exception(dev_client, clock):
    sensor(dev_client)
    session = authorize(dev_client)
    passage(dev_client, session)
    exit_authorize(dev_client)
    clock.advance(-1)
    assert_error(passage(dev_client, session, "exit"), 409, "INVALID_ENTRY_TIME")
    assert availability(dev_client)["reserved"]
    assert dev_client.get(f"/api/v1/sessions/{session['id']}").json()["status"] == "EXCEPTION"


def test_simulation_uses_all_business_workflows(dev_client, clock):
    assert_error(dev_client.post("/api/v1/simulate/entry/arrival", json={"plate_number": "CAR1"}), 409, "PARKING_FULL")
    sensor(dev_client)
    session = authorize(dev_client, simulate=True)
    assert passage(dev_client, session, simulate=True).json()["status"] == "ACTIVE"
    clock.advance(120)
    assert exit_authorize(dev_client, simulate=True).json()["status"] == "PENDING_EXIT"
    assert passage(dev_client, session, "exit", simulate=True).json()["status"] == "COMPLETED"
    assert not availability(dev_client)["available"]


@pytest.mark.parametrize("environment", ["test", "production"])
def test_simulation_disabled_outside_development(environment):
    app = create_app(Settings(environment=environment, timeout_worker_enabled=False))
    with TestClient(app) as client:
        assert not any(p.startswith("/api/v1/simulate") for p in client.get("/openapi.json").json()["paths"])
        for method, path, body in [
            ("put", "/spaces/P1/sensor", {"sensor_status": "EMPTY"}),
            ("post", "/entry/arrival", {"plate_number": "CAR1"}),
            ("post", "/entry/passage", {"session_id": "X", "plate_number": "CAR1"}),
            ("post", "/exit/arrival", {"plate_number": "CAR1"}),
            ("post", "/exit/passage", {"session_id": "X", "plate_number": "CAR1"}),
        ]:
            assert getattr(client, method)("/api/v1/simulate" + path, json=body).status_code == 404


def test_development_swagger_documents_operations_and_errors(dev_client):
    schema = dev_client.get("/openapi.json").json()
    for path in ["/api/v1/entry/authorize", "/api/v1/exit/authorize", "/api/v1/entry/confirm", "/api/v1/exit/confirm"]:
        operation = schema["paths"][path]["post"]
        assert "422" in operation["responses"] and "409" in operation["responses"]
    assert "/api/v1/simulate/spaces/{space_id}/sensor" in schema["paths"]
    assert schema["components"]["schemas"]["ErrorResponse"]


@pytest.mark.parametrize("body", [{}, {"plate_number": "!!!"}, {"plate_number": "---"}, {"plate_number": "A", "space_id": "P1"}])
def test_request_validation_consistent_errors(dev_client, body):
    response = dev_client.post("/api/v1/entry/authorize", json=body)
    assert_error(response, 422, "VALIDATION_ERROR")
    assert response.json()["error"]["details"]


def test_sensor_validation_and_unknown_space(dev_client, clock):
    assert_error(dev_client.put("/api/v1/simulate/spaces/P1/sensor", json={"sensor_status": "AVAILABLE"}), 422, "VALIDATION_ERROR")
    assert_error(dev_client.put("/api/v1/simulate/spaces/P9/sensor", json={"sensor_status": "EMPTY"}), 404, "SPACE_NOT_FOUND")
    sensor(dev_client)
    clock.advance(-1)
    assert_error(dev_client.put("/api/v1/simulate/spaces/P1/sensor", json={"sensor_status": "UNKNOWN"}), 409, "STALE_SENSOR_EVENT")
    assert availability(dev_client)["sensor_status"] == "EMPTY"


@pytest.mark.parametrize("same_plate", [False, True])
def test_simultaneous_arrivals_are_atomic(dev_client, dev_app, engine, same_plate):
    sensor(dev_client)
    sensor(dev_client, space="P2")
    count = 8
    barrier = Barrier(count)

    def arrive(number):
        with TestClient(dev_app) as client:
            barrier.wait(timeout=10)
            return client.post("/api/v1/entry/authorize", json={"plate_number": "SAME1" if same_plate else f"CAR{number}"})

    with ThreadPoolExecutor(max_workers=count) as executor:
        results = list(executor.map(arrive, range(count)))
    successful = [r.json() for r in results if r.status_code == 201]
    assert len(successful) == (1 if same_plate else 2), [(r.status_code, r.text) for r in results]
    assert len({s["space_id"] for s in successful}) == len(successful)
    for response in results:
        if response.status_code != 201:
            assert_error(response, 409, "OPEN_SESSION_EXISTS" if same_plate else "PARKING_FULL")
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(ParkingSession)) == len(successful)
        assert db.scalar(select(func.count()).select_from(Vehicle)) == len(successful)


@pytest.mark.parametrize("duration,rate,grace,expected", [
    (3600, None, 0, None), (0, "12", 0, "0.00"),
    (3600, "12", 0, "12.00"), (3660, "12", 60, "12.00"),
    (59, "12", 60, "0.00"), (1, "18", 0, "0.01"),
])
def test_pricing_policy(duration, rate, grace, expected):
    value = PricingPolicy(Decimal(rate) if rate is not None else None, grace).calculate(duration)
    assert value == (Decimal(expected) if expected is not None else None)


def test_invalid_pricing_policy_and_negative_duration():
    for rate, grace in [(Decimal("-1"), 0), (Decimal("NaN"), 0), (None, -1)]:
        with pytest.raises(ValueError):
            PricingPolicy(rate, grace)
    with pytest.raises(ValueError):
        PricingPolicy().calculate(-1)


def test_settings_safe_defaults_and_validation(monkeypatch):
    for key in ("PARKING_ENV", "PARKING_HOURLY_RATE", "PARKING_GRACE_SECONDS", "PARKING_ENTRY_TIMEOUT_SECONDS"):
        monkeypatch.delenv(key, raising=False)
    assert Settings.from_env().environment == "production"
    assert Settings.from_env().hourly_rate is None
    monkeypatch.setenv("PARKING_ENV", "development")
    monkeypatch.setenv("PARKING_HOURLY_RATE", "5.50")
    assert Settings.from_env().hourly_rate == Decimal("5.50")
    with pytest.raises(ValueError):
        Settings(pending_entry_timeout_seconds=0)
    with pytest.raises(ValueError):
        Settings(hourly_rate="Infinity")


@pytest.mark.parametrize("seconds,total", [
    (0, 5), (1, 5), (1200, 5), (3600, 5), (3600.000001, 7), (3660, 7),
    (7200, 7), (7201, 12), (10800, 12), (10801, 17), (18000, 22), (86401, 122),
])
def test_shekel_tariff_on_confirmed_exit(engine, clock, seconds, total, monkeypatch):
    monkeypatch.setenv("PARKING_TIERED_ILS", "true")
    with Session(engine) as db:
        service = ParkingService(db, Settings.from_env(), clock)
        service.update_sensor("P1", "EMPTY")
        visit = service.authorize_entry("CAR1")
        service.confirm_entry(visit.id, "CAR1")
        service.authorize_exit("CAR1")
        clock.advance(seconds)
        completed = service.confirm_exit(visit.id, "CAR1")
        assert completed.parking_duration == int(seconds)
        assert completed.fee == Decimal(total)
        clock.advance(3600)
        assert service.confirm_exit(visit.id, "CAR1").fee == Decimal(total)


def test_default_policy_stores_no_fee(engine, clock):
    with Session(engine) as db:
        service = ParkingService(db, Settings(), clock)
        service.update_sensor("P1", "EMPTY")
        session = service.authorize_entry("CAR1")
        service.confirm_entry(session.id, "CAR1")
        service.authorize_exit("CAR1")
        clock.advance(1800)
        completed = service.confirm_exit(session.id, "CAR1")
        assert completed.parking_duration == 1800 and completed.fee is None


def test_failed_fee_calculation_rolls_back_completion(engine, clock, monkeypatch):
    with Session(engine) as db:
        service = ParkingService(db, Settings(), clock)
        service.update_sensor("P1", "EMPTY")
        session = service.authorize_entry("CAR1")
        service.confirm_entry(session.id, "CAR1")
        service.authorize_exit("CAR1")
        def broken(*_):
            raise RuntimeError("Pricing unavailable")
        monkeypatch.setattr(PricingPolicy, "calculate", broken)
        with pytest.raises(RuntimeError, match="Pricing unavailable"):
            service.confirm_exit(session.id, "CAR1")
        saved = db.get(ParkingSession, session.id)
        assert saved.status == SessionStatus.PENDING_EXIT
        assert saved.exit_at is saved.parking_duration is saved.fee is None


def test_cancelled_session_cannot_confirm_entry_or_exit(dev_client, engine):
    sensor(dev_client)
    session = authorize(dev_client)
    with Session(engine) as db:
        db.get(ParkingSession, session["id"]).status = SessionStatus.CANCELLED
        db.commit()
    assert_error(passage(dev_client, session), 409, "INVALID_SESSION_STATE")
    assert_error(passage(dev_client, session, "exit"), 409, "INVALID_SESSION_STATE")
    assert_error(exit_authorize(dev_client), 409, "NO_ACTIVE_SESSION")


@pytest.mark.parametrize("direction", ["entry", "exit"])
def test_concurrent_passage_retries_are_idempotent(dev_client, dev_app, direction):
    sensor(dev_client)
    session = authorize(dev_client)
    if direction == "exit":
        passage(dev_client, session)
        exit_authorize(dev_client)
    barrier = Barrier(4)

    def confirm(_):
        with TestClient(dev_app) as client:
            barrier.wait(timeout=10)
            return passage(client, session, direction)

    with ThreadPoolExecutor(max_workers=4) as executor:
        responses = list(executor.map(confirm, range(4)))
    assert all(response.status_code == 200 for response in responses)
    assert all(response.json() == responses[0].json() for response in responses)


@pytest.mark.parametrize("lock", ["writer", "reader"])
def test_database_busy_at_begin_or_commit_returns_retryable_error(dev_app, engine, lock):
    short_wait_engine = create_engine(engine.url, connect_args={"check_same_thread": False, "timeout": 0.01})
    with Session(engine) as db:
        db.get(ParkingSpace, "P1").sensor_status = "EMPTY"
        db.commit()

    def short_wait_db():
        with Session(short_wait_engine) as db:
            yield db

    dev_app.dependency_overrides[get_db] = short_wait_db
    try:
        with engine.connect() as holder:
            holder.exec_driver_sql("BEGIN IMMEDIATE" if lock == "writer" else "BEGIN")
            holder.exec_driver_sql("SELECT * FROM parking_spaces").fetchall()
            with TestClient(dev_app) as client:
                response = client.post("/api/v1/entry/authorize", json={"plate_number": "CAR1"})
                assert_error(response, 503, "DATABASE_BUSY")
                assert response.headers["Retry-After"] == "1"
            holder.rollback()
        with Session(engine) as db:
            assert db.scalar(select(func.count()).select_from(ParkingSession)) == 0
            assert db.scalar(select(func.count()).select_from(Vehicle)) == 0
    finally:
        short_wait_engine.dispose()


def test_unexpected_error_response_and_rollback(dev_app, dev_client, monkeypatch):
    sensor(dev_client)
    session = authorize(dev_client)
    passage(dev_client, session)
    exit_authorize(dev_client)

    def broken(*_):
        raise RuntimeError("Private database details")

    monkeypatch.setattr(PricingPolicy, "calculate", broken)
    with TestClient(dev_app, raise_server_exceptions=False) as client:
        response = passage(client, session, "exit")
        assert_error(response, 500, "INTERNAL_ERROR")
        assert "Private" not in response.text
    saved = dev_client.get(f"/api/v1/sessions/{session['id']}").json()
    assert saved["status"] == "PENDING_EXIT"
    assert saved["exit_at"] is saved["fee"] is saved["parking_duration"] is None


def test_passage_clock_before_authorization_reserves_exception(dev_client, clock):
    sensor(dev_client)
    session = authorize(dev_client)
    clock.advance(-1)
    assert_error(passage(dev_client, session), 409, "CLOCK_ERROR")
    assert availability(dev_client)["reserved"]


def test_validation_errors_do_not_change_legacy_error_format(dev_client):
    assert dev_client.get("/api/v1/spaces/P9").json() == {"detail": "Parking space not found"}
    response = dev_client.get("/api/v1/entry/not-found")
    assert_error(response, 404, "HTTP_404")

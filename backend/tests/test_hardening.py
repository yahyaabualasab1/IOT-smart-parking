import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import json
import secrets
from threading import Barrier, Event
import time

from fastapi import Depends
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.api.hardening import get_gate_service, get_reconciliation_service
from app.api.workflows import get_service
from app.config import Settings
from app.db.database import get_db
from app.main import create_app
from app.models import Gate, GateCommand, ParkingSession, ParkingSpace, ReconciliationAudit, SessionStatus, Vehicle
from app.services.gates import GateService
from app.services.parking import ParkingService
from app.services.reconciliation import ReconciliationService
from app.services.worker import TimeoutWorker


class Clock:
    now = datetime(2031, 1, 1, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, seconds=1):
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def hard(engine):
    tokens = {role: secrets.token_urlsafe(32) for role in ("admin", "operator", "device", "viewer")}
    settings = Settings(environment="development", timeout_worker_enabled=False, auth_principals=[
        {"name": role + "-one", "role": role, "token_sha256": hashlib.sha256(token.encode()).hexdigest()}
        for role, token in tokens.items()
    ])
    app = create_app(settings, session_factory=sessionmaker(engine))
    clock = Clock()

    def database():
        with Session(engine) as db:
            yield db

    def dependency(service):
        def scoped(db: Session = Depends(get_db)):
            return service(db, settings, clock)
        return scoped

    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_service] = dependency(ParkingService)
    app.dependency_overrides[get_gate_service] = dependency(GateService)
    app.dependency_overrides[get_reconciliation_service] = dependency(ReconciliationService)
    with TestClient(app) as client:
        yield app, client, clock, tokens


def headers(hard, role="admin"):
    return {"Authorization": "Bearer " + hard[3][role]}


def post(hard, path, body=None, role="admin"):
    return hard[1].post("/api/v1" + path, json=body, headers=headers(hard, role))


def observe(hard, state="EMPTY"):
    response = hard[1].put("/api/v1/simulate/spaces/P1/sensor", json={"sensor_status": state}, headers=headers(hard))
    assert response.status_code == 200, response.text
    return response.json()


def entered_pending(hard):
    observe(hard)
    response = post(hard, "/entry/authorize", {"plate_number": "CAR1"}, "operator")
    assert response.status_code == 201, response.text
    return response.json()


def exception(hard):
    session = entered_pending(hard)
    hard[2].advance(301)
    assert post(hard, "/parking/expire-pending-entries").status_code == 200
    hard[2].advance()
    return session


def reconciliation(key="request-one", **changes):
    return {"request_id": key, "reason": "Operator verified vehicle is outside the facility", "confirmed_vehicle_offsite": True, **changes}


def reconcile(hard, session, body=None):
    return post(hard, f"/admin/exceptions/{session['id']}/reconcile", body or reconciliation())


def command(hard, session=None, action="OPEN", key="command-one", gate="entrance"):
    body = {"action": action, "idempotency_key": key}
    if session is not None:
        body["session_id"] = session["id"]
    return post(hard, f"/gates/{gate}/commands", body, "operator")


@pytest.mark.parametrize("path,method,body", [
    ("/entry/authorize", "post", {"plate_number": "CAR1"}),
    ("/exit/authorize", "post", {"plate_number": "CAR1"}),
    ("/entry/confirm", "post", {"plate_number": "CAR1", "session_id": "x"}),
    ("/exit/confirm", "post", {"plate_number": "CAR1", "session_id": "x"}),
    ("/simulate/spaces/P1/sensor", "put", {"sensor_status": "EMPTY"}),
    ("/admin/exceptions", "get", None),
    ("/admin/reconciliation-audits", "get", None),
    ("/parking/expire-pending-entries", "post", None),
    ("/vehicles", "get", None), ("/sessions", "get", None),
    ("/gates", "get", None),
    ("/gates/entrance/commands", "post", {"action": "CLOSE", "idempotency_key": "x"}),
    ("/gates/commands/x/ack", "post", {"accepted": True}),
])
def test_protected_routes_reject_missing_credentials(hard, path, method, body):
    kwargs = {"json": body} if method != "get" else {}
    response = getattr(hard[1], method)("/api/v1" + path, **kwargs)
    assert response.status_code == 401, response.text
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("credential", ["", "Basic invalid", "Bearer short", "Bearer " + "x" * 64, "Bearer " + "x" * 1025])
def test_invalid_authentication(hard, credential):
    assert hard[1].get("/api/v1/auth/me", headers={"Authorization": credential}).status_code == 401


@pytest.mark.parametrize("role", ["admin", "operator", "device", "viewer"])
def test_role_permissions_and_identity(hard, role):
    me = hard[1].get("/api/v1/auth/me", headers=headers(hard, role))
    assert me.json() == {"name": role + "-one", "role": role}
    response = post(hard, "/entry/authorize", {"plate_number": "CAR1"}, role)
    assert response.status_code == (409 if role in ("admin", "operator") else 403)
    response = post(hard, "/entry/confirm", {"plate_number": "CAR1", "session_id": "x"}, role)
    assert response.status_code == (404 if role in ("admin", "device") else 403)
    assert hard[1].get("/api/v1/admin/exceptions", headers=headers(hard, role)).status_code == (200 if role == "admin" else 403)
    assert hard[1].get("/api/v1/vehicles", headers=headers(hard, role)).status_code == (403 if role == "device" else 200)
    response = hard[1].put("/api/v1/simulate/spaces/P1/sensor", json={"sensor_status": "EMPTY"}, headers=headers(hard, role))
    assert response.status_code == (200 if role == "admin" else 403)


def test_no_credentials_fail_closed_but_health_and_spaces_remain_public():
    app = create_app(Settings(timeout_worker_enabled=False))
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + secrets.token_urlsafe(32)}).status_code == 401


def test_secret_configuration_validation_and_environment(monkeypatch):
    token = secrets.token_urlsafe(32)
    principal = {"name": "admin", "role": "admin", "token_sha256": hashlib.sha256(token.encode()).hexdigest()}
    monkeypatch.setenv("PARKING_AUTH_PRINCIPALS", json.dumps([principal]))
    assert Settings.from_env().auth_principals[0].name == "admin"
    assert principal["token_sha256"] not in repr(Settings.from_env())
    with pytest.raises(ValueError):
        Settings(auth_principals=[principal, principal])
    with pytest.raises(ValueError):
        Settings(auth_principals=[{**principal, "token_sha256": "bad"}])
    with pytest.raises(ValueError):
        Settings(timeout_check_interval_seconds=0)


def test_successful_reconciliation_is_audited_idempotent_and_preserves_space(hard, engine):
    session = exception(hard)
    observe(hard)
    with Session(engine) as db:
        space = db.get(ParkingSpace, "P1")
        before = (space.sensor_status, space.operational_status, space.last_seen_at, space.updated_at)
    response = reconcile(hard, session)
    assert response.status_code == 200, response.text
    audit = response.json()
    assert audit["actor"] == "admin-one"
    assert (audit["before_status"], audit["after_status"], audit["outcome"]) == ("EXCEPTION", "CANCELLED", "RECONCILED")
    assert reconcile(hard, session).json() == audit
    with Session(engine) as db:
        saved = db.get(ParkingSession, session["id"])
        assert saved.status == SessionStatus.CANCELLED
        assert saved.entry_at is saved.exit_at is saved.fee is None
        space = db.get(ParkingSpace, "P1")
        assert (space.sensor_status, space.operational_status, space.last_seen_at, space.updated_at) == before
        assert db.scalar(select(func.count()).select_from(ReconciliationAudit)) == 1
    assert hard[1].get("/api/v1/admin/exceptions", headers=headers(hard)).json() == []
    assert hard[1].get("/api/v1/parking/availability").json()[0]["available"]


@pytest.mark.parametrize("state", ["UNKNOWN", "OCCUPIED"])
def test_reconciliation_never_releases_unsafe_sensor_state(hard, engine, state):
    session = exception(hard)
    observe(hard, state)
    response = reconcile(hard, session)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "PHYSICAL_STATE_UNSAFE"
    with Session(engine) as db:
        assert db.get(ParkingSession, session["id"]).status == SessionStatus.EXCEPTION
        audit = db.scalar(select(ReconciliationAudit))
        assert audit.outcome == "REJECTED" and audit.sensor_status == state


def test_reconciliation_requires_explicit_confirmation_reason_and_freshness(hard):
    session = exception(hard)
    response = reconcile(hard, session, reconciliation(confirmed_vehicle_offsite=False))
    assert response.json()["error"]["code"] == "CONFIRMATION_REQUIRED"
    assert reconcile(hard, session, reconciliation(reason="short")).status_code == 422
    assert reconcile(hard, session, reconciliation(confirmed_vehicle_offsite="true")).status_code == 422
    assert reconcile(hard, session, reconciliation("stale-before")).json()["error"]["code"] == "FRESH_SENSOR_REQUIRED"
    observe(hard)
    hard[2].advance(31)
    assert reconcile(hard, session, reconciliation("stale-age")).json()["error"]["code"] == "FRESH_SENSOR_REQUIRED"
    observe(hard)
    assert reconcile(hard, session, reconciliation("fresh")).status_code == 200


def test_rejected_requests_idempotency_conflicts_and_admin_only(hard):
    session = exception(hard)
    first = reconcile(hard, session)
    assert first.status_code == 409
    observe(hard)
    # Same rejected request cannot silently change into a release after evidence changes.
    assert reconcile(hard, session).status_code == 409
    assert reconcile(hard, session, reconciliation(reason="Different reason for this attempt")).json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    for role in ("operator", "device", "viewer"):
        assert post(hard, f"/admin/exceptions/{session['id']}/reconcile", reconciliation("other"), role).status_code == 403
    assert reconcile(hard, session, reconciliation("corrected")).status_code == 200


def test_unknown_and_non_exception_attempts_audited(hard):
    unknown = reconcile(hard, {"id": "missing"})
    assert unknown.status_code == 404
    session = entered_pending(hard)
    response = reconcile(hard, session, reconciliation("not-exception"))
    assert response.json()["error"]["code"] == "NOT_EXCEPTION"
    audits = hard[1].get("/api/v1/admin/reconciliation-audits", headers=headers(hard)).json()
    assert len(audits) == 2 and all(a["outcome"] == "REJECTED" for a in audits)


@pytest.mark.parametrize("action", ["UPDATE reconciliation_audits SET reason='tamper'", "DELETE FROM reconciliation_audits"])
def test_audit_history_is_database_append_only(hard, engine, action):
    reconcile(hard, {"id": "missing"})
    with Session(engine) as db:
        with pytest.raises(IntegrityError, match="append-only"):
            db.execute(text(action))


@pytest.mark.parametrize("same_key", [True, False])
def test_concurrent_reconciliation_cannot_release_twice(hard, engine, same_key):
    session = exception(hard)
    observe(hard)
    barrier = Barrier(4)
    def attempt(n):
        with TestClient(hard[0]) as client:
            barrier.wait(timeout=10)
            return client.post(f"/api/v1/admin/exceptions/{session['id']}/reconcile",
                               json=reconciliation("shared" if same_key else f"attempt-{n}"), headers=headers(hard))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(attempt, range(4)))
    assert sum(r.status_code == 200 for r in results) == (4 if same_key else 1)
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(ReconciliationAudit)) == (1 if same_key else 4)


def test_gate_lifecycle_ids_ack_retries_and_logical_state(hard):
    session = entered_pending(hard)
    response = command(hard, session)
    assert response.status_code == 201, response.text
    issued = response.json()
    assert issued["status"] == "PENDING" and issued["id"]
    assert command(hard, session).json() == issued
    pending = hard[1].get("/api/v1/gates/entrance/commands/pending", headers=headers(hard, "device")).json()
    assert pending == [issued]
    ack = post(hard, f"/gates/commands/{issued['id']}/ack", {"accepted": True}, "device")
    assert ack.status_code == 200 and ack.json()["status"] == "ACKNOWLEDGED"
    hard[2].advance(5)
    assert post(hard, f"/gates/commands/{issued['id']}/ack", {"accepted": True}, "device").json() == ack.json()
    assert post(hard, f"/gates/commands/{issued['id']}/ack", {"accepted": False}, "device").status_code == 409
    gates = hard[1].get("/api/v1/gates", headers=headers(hard, "viewer")).json()
    assert next(g for g in gates if g["id"] == "entrance")["logical_state"] == "OPEN"
    closing = command(hard, action="CLOSE", key="close").json()
    # An old duplicate ACK must not overwrite a newer pending command's UNKNOWN state.
    post(hard, f"/gates/commands/{issued['id']}/ack", {"accepted": True}, "device")
    gates = hard[1].get("/api/v1/gates", headers=headers(hard)).json()
    assert next(g for g in gates if g["id"] == "entrance")["logical_state"] == "UNKNOWN"
    assert post(hard, f"/gates/commands/{closing['id']}/ack", {"accepted": True}, "device").status_code == 200


def test_gate_open_requires_matching_live_authorization(hard):
    assert command(hard).status_code == 422
    session = entered_pending(hard)
    assert command(hard, session, gate="exit").json()["error"]["code"] == "GATE_NOT_AUTHORIZED"
    hard[2].advance(300)
    assert command(hard, session).status_code == 409
    assert post(hard, "/gates/missing/commands", {"action": "CLOSE", "idempotency_key": "x"}, "operator").status_code == 404


def test_exit_gate_requires_pending_exit_and_does_not_confirm_passage(hard):
    session = entered_pending(hard)
    passage_body = {"plate_number": "CAR1", "session_id": session["id"]}
    assert post(hard, "/entry/confirm", passage_body, "device").status_code == 200
    assert command(hard, session, gate="exit").status_code == 409
    assert post(hard, "/exit/authorize", {"plate_number": "CAR1"}, "operator").status_code == 200
    issued = command(hard, session, gate="exit").json()
    assert post(hard, f"/gates/commands/{issued['id']}/ack", {"accepted": True}, "device").status_code == 200
    saved = hard[1].get(f"/api/v1/sessions/{session['id']}", headers=headers(hard)).json()
    assert saved["status"] == "PENDING_EXIT" and saved["exit_at"] is None


def test_gate_expiry_late_ack_and_invalidated_session(hard):
    session = entered_pending(hard)
    issued = command(hard, session).json()
    hard[2].advance(30)
    response = post(hard, f"/gates/commands/{issued['id']}/ack", {"accepted": True}, "device")
    assert response.status_code == 409 and response.json()["error"]["code"] == "COMMAND_EXPIRED"
    assert command(hard, session).json()["status"] == "EXPIRED"
    renewed = command(hard, session, key="new-command").json()
    hard[2].advance(301)
    post(hard, "/parking/expire-pending-entries")
    assert hard[1].get("/api/v1/gates/entrance/commands/pending", headers=headers(hard, "device")).json() == []
    assert post(hard, f"/gates/commands/{renewed['id']}/ack", {"accepted": True}, "device").status_code == 409


def test_gate_pending_commands_block_reconciliation(hard):
    session = entered_pending(hard)
    issued = command(hard, session)
    assert issued.status_code == 201
    hard[2].advance(301)
    post(hard, "/parking/expire-pending-entries")
    hard[2].advance()
    observe(hard)
    assert reconcile(hard, session).json()["error"]["code"] == "GATE_COMMAND_PENDING"
    hard[1].get("/api/v1/gates/entrance/commands/pending", headers=headers(hard, "device"))
    assert reconcile(hard, session, reconciliation("after-expiry")).status_code == 200


@pytest.mark.parametrize("same_key", [True, False])
def test_concurrent_gate_requests_are_idempotent_or_conflict(hard, engine, same_key):
    session = entered_pending(hard)
    barrier = Barrier(4)
    def attempt(n):
        with TestClient(hard[0]) as client:
            barrier.wait(timeout=10)
            return client.post("/api/v1/gates/entrance/commands", json={"action": "OPEN", "session_id": session["id"],
                "idempotency_key": "shared" if same_key else f"gate-{n}"}, headers=headers(hard, "operator"))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(attempt, range(4)))
    assert sum(r.status_code == 201 for r in results) == (4 if same_key else 1)
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(GateCommand)) == 1


def test_gate_role_failures_and_schema(hard):
    for role in ("device", "viewer"):
        assert post(hard, "/gates/entrance/commands", {"action": "CLOSE", "idempotency_key": "x"}, role).status_code == 403
    for role in ("operator", "viewer"):
        assert post(hard, "/gates/commands/x/ack", {"accepted": True}, role).status_code == 403
    schema = hard[1].get("/openapi.json").json()
    assert "HTTPBearer" in schema["components"]["securitySchemes"]
    assert schema["paths"]["/api/v1/entry/authorize"]["post"]["security"]


def add_expired_session(engine):
    with Session(engine) as db:
        vehicle = Vehicle(plate_number="EXPIRED1")
        session = ParkingSession(vehicle=vehicle, space_id="P1", authorized_at=datetime.now(timezone.utc)-timedelta(seconds=600))
        db.add(session)
        db.commit()
        return session.id


def test_lifespan_starts_periodic_worker_and_drains_shutdown(engine):
    session_id = add_expired_session(engine)
    app = create_app(Settings(environment="test", timeout_check_interval_seconds=0.02), session_factory=sessionmaker(engine))
    with TestClient(app) as client:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with Session(engine) as db:
                if db.get(ParkingSession, session_id).status == SessionStatus.EXCEPTION:
                    break
            time.sleep(0.01)
        else:
            pytest.fail("Automatic timeout worker did not process pending session")
        # A second overdue session verifies periodic processing after startup.
        with Session(engine) as db:
            other = ParkingSession(vehicle=Vehicle(plate_number="EXPIRED2"), space_id="P2",
                                   authorized_at=datetime.now(timezone.utc)-timedelta(seconds=600))
            db.add(other); db.commit(); second_id = other.id
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with Session(engine) as db:
                if db.get(ParkingSession, second_id).status == SessionStatus.EXCEPTION:
                    break
            time.sleep(0.01)
        else:
            pytest.fail("Periodic timeout sweep did not run")
        assert client.get("/health").status_code == 200
    assert app.state.timeout_worker.task is None
    with Session(engine) as db:
        assert db.get(ParkingSpace, "P1").sensor_status == "UNKNOWN"
        assert db.get(ParkingSession, session_id).exception_at is not None


def test_worker_start_stop_idempotency_and_retry_after_failure(engine, monkeypatch):
    worker = TimeoutWorker(sessionmaker(engine), Settings(timeout_check_interval_seconds=0.01))
    calls = []
    original = ParkingService.expire_pending_entries
    def transient(service):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("Temporary test failure")
        return original(service)
    monkeypatch.setattr(ParkingService, "expire_pending_entries", transient)
    async def exercise():
        await worker.start()
        task = worker.task
        await worker.start()
        assert worker.task is task
        for _ in range(100):
            if len(calls) >= 2:
                break
            await asyncio.sleep(0.01)
        await worker.stop()
        await worker.stop()
        assert task.done() and worker.task is None and len(calls) >= 2
        await worker.start()
        await worker.stop()
    asyncio.run(exercise())


def test_multiple_workers_process_timeout_once(engine):
    session_id = add_expired_session(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE timeout_transitions (id TEXT)")
        connection.exec_driver_sql("CREATE TRIGGER count_timeouts AFTER UPDATE OF status ON parking_sessions WHEN OLD.status='PENDING_ENTRY' AND NEW.status='EXCEPTION' BEGIN INSERT INTO timeout_transitions VALUES (NEW.id); END")
    workers = [TimeoutWorker(sessionmaker(engine), Settings()) for _ in range(2)]
    barrier = Barrier(2)
    def sweep(worker):
        barrier.wait(timeout=10)
        worker.sweep()
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(sweep, workers))
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT id FROM timeout_transitions").fetchall() == [(session_id,)]


def test_reconciliation_checks_conflicts_even_if_database_is_corrupted(hard, engine):
    session = exception(hard)
    observe(hard)
    # Deliberately damage only this isolated DB to exercise the service safeguard.
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP INDEX uq_open_session_space")
    with Session(engine) as db:
        db.add(ParkingSession(vehicle=Vehicle(plate_number="CONFLICT"), space_id="P1"))
        db.commit()
    response = reconcile(hard, session)
    assert response.json()["error"]["code"] == "RESERVATION_CONFLICT"
    with Session(engine) as db:
        assert db.get(ParkingSession, session["id"]).status == SessionStatus.EXCEPTION


def test_rejected_gate_ack_and_command_key_conflict(hard):
    session = entered_pending(hard)
    issued = command(hard, session).json()
    assert command(hard, action="CLOSE").json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    rejected = post(hard, f"/gates/commands/{issued['id']}/ack", {"accepted": False}, "device")
    assert rejected.status_code == 200 and rejected.json()["status"] == "REJECTED"
    assert post(hard, f"/gates/commands/{issued['id']}/ack", {"accepted": False}, "device").json() == rejected.json()
    assert command(hard, session).json()["status"] == "REJECTED"


def test_gate_ack_rechecks_session_authorization(hard):
    session = entered_pending(hard)
    issued = command(hard, session).json()
    post(hard, "/entry/confirm", {"session_id": session["id"], "plate_number": "CAR1"}, "device")
    response = post(hard, f"/gates/commands/{issued['id']}/ack", {"accepted": True}, "device")
    assert response.status_code == 409 and response.json()["error"]["code"] == "GATE_NOT_AUTHORIZED"
    assert hard[1].get(f"/api/v1/gates/commands/{issued['id']}", headers=headers(hard)).json()["status"] == "REJECTED"


def test_worker_expires_gate_commands(engine):
    with Session(engine) as db:
        db.add(GateCommand(gate_id="entrance", idempotency_key="old-command", actor="test",
                           action="CLOSE", status="PENDING", expires_at=datetime.now(timezone.utc)-timedelta(seconds=5)))
        db.commit()
    worker = TimeoutWorker(sessionmaker(engine), Settings())
    worker.sweep()
    worker.sweep()
    with Session(engine) as db:
        assert db.scalar(select(GateCommand)).status == "EXPIRED"
        assert db.get(Gate, "entrance").logical_state == "UNKNOWN"


def test_worker_shutdown_waits_for_running_sweep():
    worker = TimeoutWorker(None, Settings())
    started, release, finished = Event(), Event(), Event()
    def sweep():
        started.set()
        assert release.wait(3)
        finished.set()
    worker.sweep = sweep
    async def exercise():
        await worker.start()
        assert await asyncio.to_thread(started.wait, 2)
        stopping = asyncio.create_task(worker.stop())
        await asyncio.sleep(0.01)
        assert not stopping.done()
        release.set()
        await stopping
        assert finished.is_set() and worker.task is None
    asyncio.run(exercise())


def test_worker_can_be_disabled_without_touching_database():
    def forbidden_factory():
        pytest.fail("Disabled worker attempted database access")
    app = create_app(Settings(timeout_worker_enabled=False), session_factory=forbidden_factory)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert app.state.timeout_worker.task is None

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.database import BASE_DIR, get_db
from app.main import create_app
from app.models import CameraCapture, GateCommand, ParkingSession, ParkingSpace
from app.services.anpr import MockANPR
from app.services.parking import utcnow


TOKENS = {name: f"test-only-{name}-" + "x" * 40 for name in ("entrance", "exit", "admin")}
ADMIN = {"Authorization": f"Bearer {TOKENS['admin']}"}


def settings(environment="development", mock=True, **limits):
    principals = [
        {"name": f"cam-{name}-01" if name != "admin" else "test-admin",
         "role": "camera" if name != "admin" else "admin",
         "token_sha256": sha256(token.encode()).hexdigest()}
        for name, token in TOKENS.items()
    ]
    return Settings(environment=environment, camera_mock_enabled=mock,
                    auth_principals=principals, timeout_worker_enabled=False, **limits)


def app_for(engine, config):
    factory = sessionmaker(bind=engine)
    app = create_app(config, session_factory=factory)

    def override_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    return app


def image_bytes(size=(32, 24), format="JPEG"):
    data = BytesIO()
    Image.new("RGB", size, "blue").save(data, format=format)
    return data.getvalue()


def headers(direction="entrance", plate="test- 123", **overrides):
    result = {
        "Authorization": f"Bearer {TOKENS[direction]}",
        "Content-Type": "image/jpeg",
        "X-Camera-Id": f"cam-{direction}-01",
        "X-Capture-Id": str(uuid4()),
    }
    if plate is not None:
        result["X-Mock-Plate"] = plate
    return result | overrides


def upload(client, direction="entrance", *, jpeg=None, request_headers=None):
    return client.post(f"/api/v1/cameras/{direction}/capture",
                       content=image_bytes() if jpeg is None else jpeg,
                       headers=headers(direction) if request_headers is None else request_headers)


@pytest.fixture
def camera_client(engine):
    with Session(engine) as db:
        for space in db.scalars(select(ParkingSpace)):
            space.sensor_status = "EMPTY"
        db.commit()
    with TestClient(app_for(engine, settings())) as client:
        yield client


def ack(client, command_id):
    response = client.post(f"/api/v1/gates/commands/{command_id}/ack",
                           headers=ADMIN, json={"accepted": True})
    assert response.status_code == 200, response.text


def passage(client, direction, capture):
    return client.post(f"/api/v1/simulate/{direction}/passage", headers=ADMIN,
                       json={"session_id": capture["session"]["id"],
                             "plate_number": capture["recognition"]["plate_number"]})


def clear(client, gate, capture):
    return client.post(f"/api/v1/simulate/gates/{gate}/crossing-clear/{capture['gate_command']['id']}", headers=ADMIN)


def test_entrance_and_exit_camera_cycle(camera_client):
    response = upload(camera_client)
    assert response.status_code == 201, response.text
    entry = response.json()
    assert entry["recognition"] == {
        "capture_id": entry["capture_id"], "camera_id": "cam-entrance-01",
        "plate_number": "TEST123", "confidence": 1.0, "status": "RECOGNIZED",
        "source": "mock", "timestamp": entry["recognition"]["timestamp"],
        "processing_ms": entry["recognition"]["processing_ms"],
    }
    assert entry["timestamp"].endswith("Z") and entry["recognition"]["timestamp"].endswith("Z")
    assert entry["recognition"]["processing_ms"] >= 0
    assert entry["session"]["space_id"] == "P1"
    assert entry["session"]["status"] == "PENDING_ENTRY" and entry["session"]["entry_at"] is None
    assert entry["gate_command"]["action"] == "OPEN" and entry["gate_command"]["status"] == "PENDING"
    assert clear(camera_client, "entrance", entry).status_code == 409
    ack(camera_client, entry["gate_command"]["id"])
    assert clear(camera_client, "entrance", entry).json()["error"]["code"] == "PASSAGE_NOT_CONFIRMED"
    assert passage(camera_client, "entry", entry).json()["status"] == "ACTIVE"
    close = clear(camera_client, "entrance", entry)
    assert close.status_code == 201 and close.json()["action"] == "CLOSE"
    ack(camera_client, close.json()["id"])
    assert clear(camera_client, "entrance", entry).json()["id"] == close.json()["id"]

    response = upload(camera_client, "exit")
    assert response.status_code == 201, response.text
    exit_capture = response.json()
    assert exit_capture["camera_id"] == "cam-exit-01"
    assert exit_capture["session"]["id"] == entry["session"]["id"]
    assert exit_capture["session"]["status"] == "PENDING_EXIT" and exit_capture["session"]["exit_at"] is None
    assert exit_capture["gate_command"]["gate_id"] == "exit" and exit_capture["gate_command"]["action"] == "OPEN"
    ack(camera_client, exit_capture["gate_command"]["id"])
    assert passage(camera_client, "exit", exit_capture).json()["status"] == "COMPLETED"
    close = clear(camera_client, "exit", exit_capture)
    assert close.status_code == 201 and close.json()["action"] == "CLOSE"


@pytest.mark.parametrize("request_headers, code", [
    ({"Authorization": ""}, 401),
    ({"Authorization": "Bearer " + "invalid" * 8}, 401),
    (ADMIN, 403),
    ({"X-Camera-Id": "unknown-camera"}, 403),
    ({"X-Camera-Id": "cam-exit-01", "Authorization": f"Bearer {TOKENS['exit']}"}, 403),
    ({"X-Capture-Id": "bad-id"}, 422),
    ({"Content-Type": "image/png"}, 415),
    ({"X-Mock-Plate": "??"}, 422),
])
def test_upload_validation(camera_client, request_headers, code):
    assert upload(camera_client, request_headers=headers() | request_headers).status_code == code


@pytest.mark.parametrize("jpeg", [b"", b"\xff\xd8fake\xff\xd9", image_bytes(format="PNG"), image_bytes()[:-25]])
def test_invalid_jpeg(camera_client, jpeg):
    response = upload(camera_client, jpeg=jpeg)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_JPEG"


def test_limits_for_length_stream_and_dimensions(engine):
    jpeg = image_bytes()
    with TestClient(app_for(engine, settings(camera_max_bytes=len(jpeg), camera_max_width=31))) as client:
        oversized = upload(client, jpeg=jpeg + b"extra")
        streamed = client.post("/api/v1/cameras/entrance/capture", headers=headers(),
                               content=iter([jpeg, b"extra"]))
        dimensions = upload(client, jpeg=jpeg)
    assert oversized.status_code == streamed.status_code == dimensions.status_code == 413
    assert oversized.json()["error"]["code"] == streamed.json()["error"]["code"] == "IMAGE_TOO_LARGE"
    assert dimensions.json()["error"]["code"] == "IMAGE_DIMENSIONS_EXCEEDED"


def test_concurrent_retry_processed_once_and_survives_app_recreation(camera_client, engine, monkeypatch):
    calls = []
    original = MockANPR.recognize

    def recognize(self, jpeg, capture):
        calls.append(capture.capture_id)
        return original(self, jpeg, capture)

    monkeypatch.setattr(MockANPR, "recognize", recognize)
    request_headers = headers()
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: upload(camera_client, request_headers=request_headers), range(2)))
    assert sorted(reply.status_code for reply in replies) == [201, 409]
    with TestClient(app_for(engine, settings())) as restarted:
        response = upload(restarted, request_headers=request_headers)
    assert response.status_code == 409 and response.json()["error"]["code"] == "DUPLICATE_CAPTURE"
    assert len(calls) == 1
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(CameraCapture)) == 1
        assert db.scalar(select(func.count()).select_from(ParkingSession)) == 1
        assert db.scalar(select(func.count()).select_from(GateCommand)) == 1


def test_mock_no_match_and_production_disabled(camera_client, engine):
    missing = upload(camera_client, request_headers=headers(plate=None))
    assert missing.status_code == 201 and missing.json()["recognition"]["status"] == "NO_MATCH"
    assert missing.json()["session"] is None
    with pytest.raises(ValidationError, match="Mock ANPR"):
        settings("production")
    with TestClient(app_for(engine, settings("production", mock=False))) as client:
        assert upload(client).json()["error"]["code"] == "MOCK_ANPR_DISABLED"
        disabled = upload(client, request_headers=headers(plate=None))
        assert disabled.status_code == 201 and disabled.json()["recognition"]["status"] == "UNAVAILABLE"
        assert disabled.json()["gate_command"] is None
        assert client.post("/api/v1/simulate/gates/entrance/crossing-clear/unused", headers=ADMIN).status_code == 404


def test_mock_cannot_use_default_production_database():
    database = (BASE_DIR / "smart_parking.db").as_posix()
    engine = create_engine(f"sqlite:///{database}")
    try:
        with TestClient(app_for(engine, settings())) as client:
            response = upload(client)
    finally:
        engine.dispose()
    assert response.status_code == 403 and response.json()["error"]["code"] == "MOCK_DATABASE_FORBIDDEN"


def test_camera_token_cannot_confirm_passage_or_ack(camera_client):
    capture = upload(camera_client).json()
    token = {"Authorization": f"Bearer {TOKENS['entrance']}"}
    response = camera_client.post("/api/v1/entry/confirm", headers=token,
                                  json={"session_id": capture["session"]["id"], "plate_number": "TEST123"})
    assert response.status_code == 403
    response = camera_client.post(f"/api/v1/gates/commands/{capture['gate_command']['id']}/ack",
                                  headers=token, json={"accepted": True})
    assert response.status_code == 403


def test_gate_conflict_rolls_back_reservation_and_duplicate_plate_stays_blocked(camera_client, engine):
    assert upload(camera_client).status_code == 201
    repeated = upload(camera_client)
    assert repeated.status_code == 409 and repeated.json()["authorization_error"]["code"] == "OPEN_SESSION_EXISTS"
    next_headers = headers(plate="NEXT")
    busy = upload(camera_client, request_headers=next_headers)
    assert busy.status_code == 409 and busy.json()["authorization_error"]["code"] == "GATE_COMMAND_PENDING"
    assert upload(camera_client, request_headers=next_headers).json()["error"]["code"] == "DUPLICATE_CAPTURE"
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(ParkingSession)) == 1


def test_four_reserved_spaces_block_fifth_camera_arrival(camera_client):
    for n in range(1, 5):
        reply = upload(camera_client, request_headers=headers(plate=f"CAR{n}"))
        assert reply.status_code == 201, reply.text
        capture = reply.json()
        assert capture["session"]["space_id"] == f"P{n}"
        ack(camera_client, capture["gate_command"]["id"])
        assert passage(camera_client, "entry", capture).status_code == 200
        ack(camera_client, clear(camera_client, "entrance", capture).json()["id"])
    full = upload(camera_client, request_headers=headers(plate="CAR5"))
    assert full.status_code == 409 and full.json()["authorization_error"]["code"] == "PARKING_FULL"
    spaces = camera_client.get("/api/v1/spaces").json()
    assert [space["id"] for space in spaces] == ["P1", "P2", "P3", "P4"]


def test_exit_requires_confirmed_entry(camera_client):
    assert upload(camera_client).status_code == 201
    exit_capture = upload(camera_client, "exit")
    assert exit_capture.status_code == 409
    assert exit_capture.json()["authorization_error"]["code"] == "INVALID_SESSION_STATE"


def test_camera_preserves_expired_entry_exception(camera_client, engine):
    capture = upload(camera_client).json()
    session_id = capture["session"]["id"]
    with Session(engine) as db:
        db.get(ParkingSession, session_id).authorized_at = utcnow() - timedelta(minutes=10)
        db.commit()
    denied = upload(camera_client)
    assert denied.status_code == 409 and denied.json()["authorization_error"]["code"] == "ENTRY_TIMEOUT"
    with Session(engine) as db:
        assert db.get(ParkingSession, session_id).status == "EXCEPTION"

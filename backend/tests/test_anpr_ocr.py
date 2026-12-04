"""End-to-end coverage with the installed CPU OCR model and fictional JPEGs."""
import json
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.services.anpr import CaptureContext
from app.services.parking import utcnow
from app.services.real_anpr import RealANPR
from test_cameras import ADMIN, ack, app_for, clear, headers, passage, settings, upload


pytestmark = pytest.mark.ocr
SAMPLES = Path(__file__).resolve().parents[2] / "simulator" / "anpr_samples"
MANIFEST = json.loads((SAMPLES / "manifest.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def cpu_recognizer():
    for dependency in ("cv2", "rapidocr", "onnxruntime"):
        pytest.importorskip(dependency)
    return RealANPR(Settings(environment="test", camera_anpr_mode="REAL"))


@pytest.mark.parametrize("case", MANIFEST, ids=[case["file"] for case in MANIFEST])
def test_real_ocr_samples(cpu_recognizer, case):
    context = CaptureContext(str(uuid4()), "cam-entrance-01", utcnow())
    result = cpu_recognizer.recognize((SAMPLES / case["file"]).read_bytes(), context)
    assert result.source == "real" and result.capture_id == context.capture_id
    assert result.camera_id == context.camera_id and result.processing_ms > 0
    assert result.plate_number == case["expected"]
    if case["expected"] is None:
        assert result.status == "NO_MATCH"
    else:
        assert result.status == "RECOGNIZED" and result.confidence >= 0.85


def test_real_camera_cycle_and_capacity(cpu_recognizer, engine):
    app = app_for(engine, settings(mock=False, camera_anpr_mode="REAL"))
    app.state.real_anpr = cpu_recognizer
    with TestClient(app) as client:
        for number in range(1, 5):
            assert client.put(f"/api/v1/simulate/spaces/P{number}/sensor", headers=ADMIN,
                              json={"sensor_status": "EMPTY"}).status_code == 200

        jpeg = (SAMPLES / "frontal.jpg").read_bytes()
        assert upload(client, jpeg=jpeg).json()["error"]["code"] == "MOCK_ANPR_DISABLED"
        wrong_camera = headers(plate=None) | {"X-Camera-Id": "cam-exit-01"}
        assert upload(client, jpeg=jpeg, request_headers=wrong_camera).status_code == 403
        assert upload(client, jpeg=b"not JPEG", request_headers=headers(plate=None)).status_code == 422
        absent = upload(client, jpeg=(SAMPLES / "no_plate.jpg").read_bytes(), request_headers=headers(plate=None))
        assert absent.json()["recognition"]["status"] == "NO_MATCH"
        assert absent.json()["session"] is None and absent.json()["gate_command"] is None

        for number, case in enumerate(MANIFEST[:4], 1):
            request_headers = headers(plate=None)
            jpeg = (SAMPLES / case["file"]).read_bytes()
            reply = upload(client, jpeg=jpeg, request_headers=request_headers)
            assert reply.status_code == 201, reply.text
            capture = reply.json()
            assert capture["recognition"]["plate_number"] == case["expected"]
            assert capture["session"]["space_id"] == f"P{number}"
            assert capture["session"]["status"] == "PENDING_ENTRY"
            assert capture["session"]["entry_at"] is None
            if number == 1:
                retry = upload(client, jpeg=jpeg, request_headers=request_headers)
                assert retry.status_code == 409 and retry.json()["error"]["code"] == "DUPLICATE_CAPTURE"
            ack(client, capture["gate_command"]["id"])
            assert passage(client, "entry", capture).json()["status"] == "ACTIVE"
            ack(client, clear(client, "entrance", capture).json()["id"])

        fifth = upload(client, jpeg=(SAMPLES / "blurred.jpg").read_bytes(), request_headers=headers(plate=None))
        assert fifth.status_code == 409 and fifth.json()["authorization_error"]["code"] == "PARKING_FULL"
        assert fifth.json()["gate_command"] is None
        assert [space["id"] for space in client.get("/api/v1/spaces").json()] == ["P1", "P2", "P3", "P4"]

        jpeg = (SAMPLES / "frontal.jpg").read_bytes()
        reply = upload(client, "exit", jpeg=jpeg, request_headers=headers("exit", plate=None))
        assert reply.status_code == 201, reply.text
        capture = reply.json()
        assert capture["recognition"]["source"] == "real"
        assert capture["session"]["status"] == "PENDING_EXIT" and capture["session"]["exit_at"] is None
        assert capture["gate_command"]["gate_id"] == "exit"
        ack(client, capture["gate_command"]["id"])
        assert passage(client, "exit", capture).json()["status"] == "COMPLETED"
        ack(client, clear(client, "exit", capture).json()["id"])

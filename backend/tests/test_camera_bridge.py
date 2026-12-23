from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from camera_bridge import RealANPR, snapshot, stable_frame, submit
from test_cameras import ADMIN, TOKENS, TestClient, ack, app_for, clear, passage, settings


def test_conflicting_or_interrupted_reads():
    reads = iter(["A123", "B123", "B123", "A123"])
    frames = iter([b"a", b"b", None, b"c", b"d"])
    ocr = SimpleNamespace(recognize=lambda *_: SimpleNamespace(
        status="RECOGNIZED", plate_number=next(reads)))
    assert stable_frame(lambda: next(frames), ocr) is None


@pytest.mark.parametrize("data", [b"partial", b"\xff\xd8" + b"x" * 80 + b"\xff\xd9"])
def test_incomplete_or_large_jpeg(data):
    transport = httpx.MockTransport(lambda _: httpx.Response(
        200, headers={"Content-Type": "image/jpeg"}, content=data))
    with httpx.Client(transport=transport) as camera:
        assert snapshot(camera, "192.168.1.9", 64) is None


@pytest.mark.ocr
def test_bridge_p1(engine):
    jpeg = (Path(__file__).resolve().parents[2] / "simulator/anpr_samples/frontal.jpg").read_bytes()
    config = settings(mock=False, camera_anpr_mode="REAL")

    def get_frame(request):
        assert request.url.path == "/capture" and "authorization" not in request.headers
        return httpx.Response(200, headers={"Content-Type": "image/jpeg"}, content=jpeg)

    with httpx.Client(transport=httpx.MockTransport(get_frame)) as camera:
        frame = stable_frame(lambda: snapshot(camera, "192.168.1.9", config.camera_max_bytes),
                             RealANPR(config))
    assert frame == jpeg
    with TestClient(app_for(engine, config)) as backend:
        token = TOKENS["entrance"]
        denied = submit(backend, frame, token).json()
        assert denied["session"] is None and denied["gate_command"] is None
        assert backend.put("/api/v1/simulate/spaces/P1/sensor", headers=ADMIN,
                           json={"sensor_status": "EMPTY"}).status_code == 200
        result = submit(backend, frame, token).json()
        assert result["session"]["space_id"] == "P1"
        assert result["session"]["status"] == "PENDING_ENTRY"
        assert result["gate_command"]["action"] == "OPEN"
        ack(backend, result["gate_command"]["id"])
        assert passage(backend, "entry", result).json()["status"] == "ACTIVE"
        ack(backend, clear(backend, "entrance", result).json()["id"])
        assert submit(backend, frame, token, "exit").status_code == 403
        leaving = submit(backend, frame, TOKENS["exit"], "exit").json()
        assert leaving["session"]["id"] == result["session"]["id"]
        assert leaving["session"]["status"] == "PENDING_EXIT"
        assert leaving["gate_command"]["gate_id"] == "exit"

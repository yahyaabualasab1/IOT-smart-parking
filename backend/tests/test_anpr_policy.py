"""Deterministic policy and transaction tests without running an OCR model."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

from pydantic import ValidationError
import pytest

from app.config import Settings
from app.services.anpr import MockANPR
from app.services.real_anpr import RealANPR
from test_cameras import ADMIN, app_for, camera_client, headers, settings, upload


@pytest.mark.parametrize(("readings", "expected"), [
    ([(" ab- 1234 ", 0.93)], ("RECOGNIZED", "AB1234", 0.93)),
    ([("AB1234", 0.84)], ("LOW_CONFIDENCE", None, 0.84)),
    ([("AB1234", 0.85)], ("RECOGNIZED", "AB1234", 0.85)),
    ([("AB?234", 0.98)], ("NO_MATCH", None, 0.98)),
    ([("AB1234", 0.96), ("XY5678", 0.89)], ("AMBIGUOUS", None, 0.96)),
    ([("AB1234", 0.96), ("AB1234", 0.89)], ("RECOGNIZED", "AB1234", 0.96)),
    ([], ("NO_MATCH", None, None)),
])
def test_real_recognition_policy(readings, expected):
    assert RealANPR(Settings())._select(readings) == expected


def test_custom_plate_format_and_charset():
    config = Settings(camera_anpr_characters="AB0123456789",
                      camera_anpr_plate_pattern=r"[A-Z]{2}[0-9]{4}")
    recognizer = RealANPR(config)
    assert recognizer._select([("AB-1234", 0.92)]) == ("RECOGNIZED", "AB1234", 0.92)
    assert recognizer._select([("AC1234", 0.92)]) == ("NO_MATCH", None, 0.92)
    assert recognizer._select([("1234AB", 0.92)]) == ("NO_MATCH", None, 0.92)
    assert recognizer._select([("AB?234", 0.92)]) == ("NO_MATCH", None, 0.92)
    with pytest.raises(ValidationError, match="Invalid ANPR plate pattern"):
        Settings(camera_anpr_plate_pattern="[")


def test_explicit_mode_overrides_legacy_and_mock_is_forbidden_in_production(monkeypatch):
    monkeypatch.setenv("PARKING_ENV", "test")
    monkeypatch.setenv("PARKING_CAMERA_ANPR_MODE", "real")
    monkeypatch.setenv("PARKING_CAMERA_MOCK_ENABLED", "true")
    assert Settings.from_env().anpr_mode == "REAL"
    with pytest.raises(ValidationError, match="Mock ANPR requires"):
        Settings(environment="production", camera_anpr_mode="MOCK")


@pytest.mark.parametrize(("readings", "status"), [
    ([], "NO_MATCH"),
    ([("AB1234", 0.35)], "LOW_CONFIDENCE"),
    ([("AB1234", 0.99), ("CD5555", 0.95)], "AMBIGUOUS"),
    (None, "UNAVAILABLE"),
])
def test_rejected_real_recognition_never_authorizes(engine, monkeypatch, readings, status):
    from fastapi.testclient import TestClient
    from sys import modules

    def read(_):
        if readings is None:
            raise RuntimeError("OCR unavailable")
        return readings

    monkeypatch.setitem(modules, "app.services.plate_image", SimpleNamespace(plate_crops=lambda _: []))
    app = app_for(engine, settings(mock=False, camera_anpr_mode="REAL"))
    app.state.real_anpr.reader = SimpleNamespace(read=read)
    with TestClient(app) as client:
        reply = upload(client, request_headers=headers(plate=None))
        assert reply.status_code == 201
        assert reply.json()["recognition"]["status"] == status
        assert reply.json()["recognition"]["plate_number"] is None
        assert reply.json()["session"] is None and reply.json()["gate_command"] is None
        assert client.get("/api/v1/sessions", headers=ADMIN).json() == []
        assert client.get("/api/v1/gates/entrance/commands/pending", headers=ADMIN).json() == []


def test_slow_recognition_keeps_capture_dedup_and_does_not_hold_sqlite_writer(camera_client, monkeypatch):
    started, finish = Event(), Event()
    original = MockANPR.recognize

    def waiting_recognition(self, jpeg, capture):
        started.set()
        assert finish.wait(8)
        return original(self, jpeg, capture)

    monkeypatch.setattr(MockANPR, "recognize", waiting_recognition)
    request_headers = headers()
    with ThreadPoolExecutor(max_workers=3) as pool:
        first = pool.submit(upload, camera_client, request_headers=request_headers)
        try:
            assert started.wait(5)
            repeated = pool.submit(upload, camera_client, request_headers=request_headers)
            update = pool.submit(camera_client.put, "/api/v1/simulate/spaces/P4/sensor",
                                 headers=ADMIN, json={"sensor_status": "UNKNOWN"})
            assert repeated.result(timeout=4).json()["error"]["code"] == "DUPLICATE_CAPTURE"
            assert update.result(timeout=4).status_code == 200
        finally:
            finish.set()
        assert first.result(timeout=5).status_code == 201

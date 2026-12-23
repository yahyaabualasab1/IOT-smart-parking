from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import bench_cycle as demo
from test_cameras import ADMIN, TOKENS, ack, app_for, settings


def test_no_arm_clearance_no_movement():
    with pytest.raises(RuntimeError, match="arm-free"):
        demo.cycle(None, None, None, None, "entrance", None)


def test_only_consecutive_matches(monkeypatch):
    frames = iter([b"a", b"b", None, b"c", b"d"])
    reads = iter(["OTHER", demo.PLATE, demo.PLATE, demo.PLATE])
    reader = SimpleNamespace(recognize=lambda *_: SimpleNamespace(
        status="RECOGNIZED", source="real", plate_number=next(reads)))
    monkeypatch.setattr(demo, "snapshot", lambda *_: next(frames))
    monkeypatch.setattr(demo, "sleep", lambda *_: None)
    result = demo.wait_plate(None, None, "entrance", SimpleNamespace(camera_max_bytes=20),
                             reader, demo.monotonic() + 10)
    assert result == b"d"


@pytest.mark.ocr
def test_unloaded_cycle(engine, monkeypatch):
    from app.services.bench_monitor import BenchConfig, BenchMonitor

    application = app_for(engine, settings(mock=False, camera_anpr_mode="REAL"))
    jpeg = (Path(__file__).resolve().parents[2] / "simulator/anpr_samples/frontal.jpg").read_bytes()
    events = []
    positions = dict(entrance="CLOSED", exit="CLOSED")
    monitor = BenchMonitor(BenchConfig(entrance="192.168.1.2", exit="192.168.1.3", port="COM9"))

    def apply(view):
        for d in view.devices:
            if d.id == "broker":
                d.state = "online"
        monitor.record("gate-01", positions.copy())
        for cam in demo.CAMERA_IDS.values():
            monitor.record(cam, True)
        monitor.apply(view)

    with TestClient(application) as client:
        application.state.bench_monitor = SimpleNamespace(apply=apply, stop=monitor.stop)
        client.put("/api/v1/simulate/spaces/P1/sensor", headers=ADMIN,
                   json={"sensor_status": "EMPTY"}).raise_for_status()

        def drive(port, direction, command):
            events.append((direction, command["action"]))
            positions[direction] = "OPEN" if command["action"] == "OPEN" else "CLOSED"
            ack(client, command["id"])

        monkeypatch.setattr(demo, "PLATE", "AB1234")
        monkeypatch.setattr(demo, "drive", drive)
        monkeypatch.setattr(demo, "sleep", events.append)
        session = demo.cycle(client, ADMIN, TOKENS["entrance"], None, "entrance", jpeg, unloaded=True)
        assert demo.cycle(client, ADMIN, TOKENS["exit"], None, "exit", jpeg, session, unloaded=True) == session
        assert events == [("entrance", "OPEN"), 5, ("entrance", "CLOSE"),
                          ("exit", "OPEN"), 5, ("exit", "CLOSE")]
        assert client.get("/api/v1/sessions", headers=ADMIN).json()[0]["status"] == "COMPLETED"

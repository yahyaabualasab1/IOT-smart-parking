from pathlib import Path
from types import SimpleNamespace

import anyio
import cv2
import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

import bench_cycle
from app.services import bench_auto as auto
from app.services.bench_monitor import BenchConfig, BenchMonitor
from test_cameras import ADMIN, TOKENS, ack, app_for, settings


def background(n):
    gray = np.tile(np.arange(30, 190, dtype=np.uint8), (120, 1)) + n
    return cv2.imencode(".jpg", gray)[1].tobytes()


def test_bright_screen_recovers_thin_text_but_rejects_blank():
    from app.services.plate_image import _screen_crop
    image = np.full((240, 320), 28, np.uint8)
    cv2.rectangle(image, (35, 22), (280, 130), 250, -1)
    assert _screen_crop(image) is None
    cv2.putText(image, "ABC0123", (45, 96), cv2.FONT_HERSHEY_SIMPLEX, 1.6, 140, 3)
    assert _screen_crop(image) is not None


def test_failed_or_frozen_frames_never_clear():
    original = auto.scene(background(0))
    assert not auto.removed(None, None, original)
    assert not auto.removed(background(1), SimpleNamespace(status="NO_MATCH"), original)
    assert not auto.removed(background(2), SimpleNamespace(status="LOW_CONFIDENCE"), original)
    assert not auto.removed(background(3), SimpleNamespace(status="UNAVAILABLE"), original)
    blank = cv2.imencode(".jpg", np.zeros((100, 200), np.uint8))[1].tobytes()
    assert not auto.removed(blank, SimpleNamespace(status="NO_MATCH"), original)


def test_wait_clear_resets_on_camera_loss_and_duplicate(monkeypatch):
    worker = object.__new__(auto.BenchAuto)
    worker.stopping = SimpleNamespace(wait=lambda _: False, is_set=lambda: False)
    frames = [background(n) for n in [1, 2]] + [None] + [background(n) for n in [3, 4, 4, 5, 6, 7]]
    worker.sample = lambda *_: (frames.pop(0), SimpleNamespace(status="NO_MATCH"))
    timer = iter(range(30))
    monkeypatch.setattr(auto, "monotonic", lambda: next(timer) * 10)
    monkeypatch.setattr(auto, "removed", lambda frame, *_: bool(frame))
    worker.wait_removal(None, "entrance", background(0))
    assert not frames


@pytest.mark.ocr
def test_two_complete_cycles(engine, monkeypatch):
    app = app_for(engine, settings(mock=False, camera_anpr_mode="REAL"))
    config = BenchConfig(entrance="192.168.0.10", exit="192.168.0.11", port="COM9", unloaded_demo=True)
    monitor = BenchMonitor(config)
    positions = dict(entrance="CLOSED", exit="CLOSED")
    events = []
    jpeg = (Path(__file__).resolve().parents[2] / "simulator/anpr_samples/frontal.jpg").read_bytes()

    def apply(view):
        for d in view.devices:
            if d.id in ("broker", "park-01"):
                d.state = "online"
        monitor.record("gate-01", positions.copy())
        for cam in auto.CAMERA_IDS.values():
            monitor.record(cam, True)
        monitor.apply(view)

    with TestClient(app) as client:
        app.state.bench_monitor = SimpleNamespace(apply=apply, stop=monitor.stop)
        def empty():
            client.put("/api/v1/simulate/spaces/P1/sensor", headers=ADMIN,
                       json={"sensor_status": "EMPTY"}).raise_for_status()

        def drive(port, direction, command):
            events.append((direction, command["action"]))
            positions[direction] = "OPEN" if command["action"] == "OPEN" else "CLOSED"
            ack(client, command["id"])
            empty()

        empty()
        monkeypatch.setattr(bench_cycle, "drive", drive)
        monkeypatch.setattr(auto, "dotenv_values", lambda _: dict(PARKING_DEV_ADMIN_TOKEN=TOKENS["admin"],
            PARKING_CAMERA_ENTRANCE_TOKEN=TOKENS["entrance"], PARKING_CAMERA_EXIT_TOKEN=TOKENS["exit"]))
        bench_app = SimpleNamespace(state=SimpleNamespace(settings=app.state.settings.model_copy(
            update={"mqtt_enabled": True}), real_anpr=app.state.real_anpr))
        worker = auto.BenchAuto(bench_app, config)
        worker.settings = SimpleNamespace(mqtt_sensor_timeout_seconds=60)
        ticks = iter(range(80))
        worker.stopping = SimpleNamespace(wait=lambda _: len(events) >= 8 or next(ticks) >= 65,
                                          is_set=lambda: False)
        count = iter(range(100))
        def sample(camera, direction):
            n = next(count)
            if positions[direction] == "OPEN":
                return background(n % 20), SimpleNamespace(status="NO_MATCH")
            frame = jpeg[:2] + bytes([255, 254, 0, 3, n]) + jpeg[2:]
            if n < 2:
                return frame, SimpleNamespace(source="real", status="RECOGNIZED", plate_number="AB8234")
            return frame, SimpleNamespace(source="real", status="RECOGNIZED", plate_number="AB1234")
        worker.sample = sample
        timer = iter(range(200))
        monkeypatch.setattr(auto, "monotonic", lambda: next(timer) * 2)
        async def run():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as api:
                await anyio.to_thread.run_sync(worker.watch, auto.LocalAPI(api))
        anyio.run(run)
        assert events == [("entrance", "OPEN"), ("entrance", "CLOSE"),
                          ("exit", "OPEN"), ("exit", "CLOSE")] * 2
        assert [s["status"] for s in client.get("/api/v1/sessions", headers=ADMIN).json()] == ["COMPLETED"] * 2

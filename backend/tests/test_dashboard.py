from datetime import timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect

from app.models import CameraCapture, ParkingSpace
from app.services.parking import utcnow
from test_cameras import ADMIN, TOKENS, app_for, settings, upload


def fixture(engine, **options):
    config = settings(mock=True, **options)
    from hashlib import sha256

    from app.config import AuthPrincipalConfig

    viewer = "dashboard-test-viewer-credential-long"
    principals = config.auth_principals + (
        AuthPrincipalConfig(name="dashboard-viewer", role="viewer",
                            token_sha256=sha256(viewer.encode()).hexdigest()),
    )
    return app_for(engine, config.model_copy(update={"auth_principals": principals})), viewer


def test_dashboard_requires_user_role_and_redacts_gate_commands(engine):
    app, viewer = fixture(engine, dashboard_device_mode="simulated")
    with Session(engine) as db:
        db.get(ParkingSpace, "P1").sensor_status = "EMPTY"
        db.get(ParkingSpace, "P2").sensor_status = "OCCUPIED"
        db.add(CameraCapture(id=str(uuid4()), camera_id="cam-exit-01", request_id=str(uuid4()),
                             captured_at=utcnow() - timedelta(minutes=5)))
        db.commit()
    with TestClient(app) as client:
        assert client.get("/api/v1/dashboard/overview").status_code == 401
        camera = {"Authorization": f"Bearer {TOKENS['entrance']}"}
        assert client.get("/api/v1/dashboard/overview", headers=camera).status_code == 403
        capture = upload(client).json()
        assert capture["session"]["space_id"] == "P1"
        response = client.get("/api/v1/dashboard/overview", headers=ADMIN)
        assert response.headers["cache-control"] == "no-store"
        admin = response.json()
        assert admin["device_mode"] == "simulated"
        assert [space["id"] for space in admin["spaces"]] == ["P1", "P2", "P3", "P4"]
        assert [space["logical_status"] for space in admin["spaces"]] == ["RESERVED", "OCCUPIED", "BLOCKED", "BLOCKED"]
        assert admin["spaces"][0]["sensor_status"] == "EMPTY"
        assert admin["spaces"][0]["session"]["plate_number"] == "TEST123"
        assert admin["active_sessions"] == 1
        assert admin["gate_details_allowed"] and admin["gates"][0]["pending"]["action"] == "OPEN"
        exit_camera = next(device for device in admin["devices"] if device["id"] == "cam-exit-01")
        assert exit_camera["last_seen_at"] and exit_camera["state"] == "unknown"
        assert {event["kind"] for event in admin["activity"]} == {"Space reserved", "Image received", "Vehicle recognized"}
        safe = client.get("/api/v1/dashboard/overview", headers={"Authorization": f"Bearer {viewer}"}).json()
        assert not safe["gate_details_allowed"] and safe["gates"][0]["pending"] is None


def test_websocket_rejects_invalid_credentials_and_camera_role(engine):
    app, _ = fixture(engine)
    with TestClient(app) as client:
        for token, code in [("bad", 4401), (TOKENS["entrance"], 4403)]:
            with client.websocket_connect("/api/v1/dashboard/live") as socket:
                socket.send_json({"token": token})
                with pytest.raises(WebSocketDisconnect) as error:
                    socket.receive_json()
                assert error.value.code == code
        with pytest.raises(WebSocketDisconnect) as error:
            with client.websocket_connect("/api/v1/dashboard/live", headers={"Origin": "https://unrelated.example"}):
                pass
        assert error.value.code == 1008


def test_authenticated_websocket_notifies_of_database_change(engine):
    app, viewer = fixture(engine, frontend_origins=("http://localhost:5173",))
    with TestClient(app) as client, client.websocket_connect(
        "/api/v1/dashboard/live", headers={"Origin": "http://localhost:5173"},
    ) as socket:
        socket.send_json({"token": viewer})
        assert socket.receive_json() == {"type": "ready"}
        update = client.put("/api/v1/simulate/spaces/P4/sensor", headers=ADMIN, json={"sensor_status": "EMPTY"})
        assert update.status_code == 200
        assert socket.receive_json() == {"type": "refresh"}
        response = client.get("/api/v1/dashboard/overview",
                              headers={"Authorization": f"Bearer {viewer}", "Origin": "http://localhost:5173"})
        assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
        assert response.json()["spaces"][3]["logical_status"] == "AVAILABLE"


def test_bench_reports_are_live_and_do_not_change_gate_records(engine, monkeypatch):
    from app.services import bench_monitor as bench

    app, _ = fixture(engine)
    clock = [20]
    monkeypatch.setattr(bench, "monotonic", lambda: clock[0])
    monitor = bench.BenchMonitor(bench.BenchConfig(entrance="192.168.0.10", exit="192.168.0.11", port="COM9"))
    with TestClient(app) as client:
        app.state.bench_monitor = monitor

        def read():
            view = client.get("/api/v1/dashboard/overview", headers=ADMIN).json()
            return view["gates"][0], {d["id"]: d["state"] for d in view["devices"]}

        initial, _ = read()
        monitor.record("gate-01", {"entrance": "OPEN", "exit": "CLOSED"})
        monitor.record("cam-exit-01", True)
        monitor.record("cam-entrance-01", False)
        gate, devices = read()
        assert gate["controller_state"] == "OPEN"
        assert gate["logical_state"] == initial["logical_state"]
        assert gate["acknowledgement"] is None
        assert devices["cam-exit-01"] == devices["gate-01"] == "online"
        assert devices["cam-entrance-01"] == "offline"
        monitor.record("gate-01", None)
        gate, devices = read()
        assert gate["controller_state"] == "UNKNOWN" and devices["gate-01"] == "stale"
        clock[0] += 8
        assert read()[1]["cam-exit-01"] == "offline"
        monitor.record("cam-exit-01", True)
        assert read()[1]["cam-exit-01"] == "online"

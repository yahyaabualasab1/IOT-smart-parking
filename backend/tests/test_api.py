from decimal import Decimal

import pytest

from app.models import ParkingSession, SessionStatus, Vehicle


def test_empty_lists_and_missing_session(client):
    for path in ["/vehicles", "/sessions", "/sessions/active"]:
        response = client.get("/api/v1" + path)
        assert response.status_code == 200
        assert response.json() == []
    response = client.get("/api/v1/sessions/missing")
    assert response.status_code == 404
    assert response.json() == {"detail": "Parking session not found"}


def test_populated_responses_and_all_session_states(client, db):
    ids = []
    for number, state in enumerate(SessionStatus, 1):
        car = Vehicle(plate_number=f" car-{number} ")
        space_id = f"P{number}" if number <= 4 else "P1" if state == SessionStatus.CANCELLED else "P4"
        session = ParkingSession(vehicle=car, space_id=space_id, status=state,
                                 fee=Decimal("1.25") if state == SessionStatus.COMPLETED else None)
        db.add(session)
        db.flush()
        ids.append(session.id)
    db.commit()
    response = client.get("/api/v1/vehicles")
    assert response.status_code == 200
    assert [car["plate_number"] for car in response.json()] == [f"CAR{n}" for n in range(1, 7)]
    assert all(car["created_at"] for car in response.json())
    response = client.get("/api/v1/sessions")
    assert response.status_code == 200
    assert len(response.json()) == 6
    assert {s["status"] for s in response.json()} == set(SessionStatus)
    active = client.get("/api/v1/sessions/active")
    assert active.status_code == 200
    assert {s["status"] for s in active.json()} == {"PENDING_ENTRY", "ACTIVE", "PENDING_EXIT", "EXCEPTION"}
    detail = client.get(f"/api/v1/sessions/{ids[0]}")
    assert detail.status_code == 200
    assert detail.json() == next(s for s in response.json() if s["id"] == ids[0])
    assert set(detail.json()) == {"id", "vehicle_id", "space_id", "status", "authorized_at", "entry_at", "exit_at", "parking_duration", "fee"}
    completed = next(s for s in response.json() if s["status"] == "COMPLETED")
    assert completed["fee"] == "1.25"


def test_existing_routes_and_unknown_spaces_preserved(client):
    assert client.get("/").json() == {"message": "Welcome to Smart Parking Management System"}
    assert client.get("/health").json() == {"status": "healthy", "service": "smart-parking-backend", "version": "1.0.0"}
    response = client.get("/api/v1/spaces")
    assert response.status_code == 200
    assert [s["id"] for s in response.json()] == [f"P{n}" for n in range(1, 5)]
    assert all(s["sensor_status"] == "UNKNOWN" for s in response.json())
    assert client.get("/api/v1/spaces/p1").json() == response.json()[0]
    assert client.get("/api/v1/spaces/P9").status_code == 404


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
@pytest.mark.parametrize("path", ["/vehicles", "/sessions", "/sessions/active", "/sessions/example"])
def test_new_routes_are_read_only(client, method, path):
    assert getattr(client, method)("/api/v1" + path).status_code == 405


def test_swagger_exposes_response_schemas(client):
    assert client.get("/docs").status_code == 200
    schema = client.get("/openapi.json").json()
    for path in ["/api/v1/vehicles", "/api/v1/sessions", "/api/v1/sessions/active", "/api/v1/sessions/{session_id}"]:
        assert set(schema["paths"][path]) == {"get"}
        assert schema["paths"][path]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert "VehicleResponse" in schema["components"]["schemas"]
    assert "ParkingSessionResponse" in schema["components"]["schemas"]

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.schemas.parking import ParkingSessionResponse
from app.schemas.workflow import AvailabilityResponse


class DashboardSession(ParkingSessionResponse):
    plate_number: str


class DashboardSpace(AvailabilityResponse):
    logical_status: Literal["AVAILABLE", "OCCUPIED", "RESERVED", "BLOCKED"]
    session: DashboardSession | None = None


class GateEvent(BaseModel):
    action: str
    status: str
    at: datetime
    expires_at: datetime | None = None


class DashboardGate(BaseModel):
    id: str
    logical_state: str
    pending: GateEvent | None = None
    acknowledgement: GateEvent | None = None
    updated_at: datetime | None = None


class DashboardDevice(BaseModel):
    id: str
    state: Literal["online", "offline", "unknown", "stale"]
    last_seen_at: datetime | None = None
    evidence: Literal["service", "broker", "heartbeat", "capture"]


class Activity(BaseModel):
    id: str
    kind: str
    subject: str
    detail: str | None = None
    at: datetime


class DashboardOverview(BaseModel):
    spaces: list[DashboardSpace]
    gates: list[DashboardGate]
    devices: list[DashboardDevice]
    activity: list[Activity]
    active_sessions: int
    gate_details_allowed: bool
    environment: str
    device_mode: Literal["unknown", "simulated", "physical"]

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from app.schemas.parking import ParkingSessionResponse
from app.time import as_utc


class ExceptionResponse(ParkingSessionResponse):
    exception_at: datetime | None

    @field_validator("exception_at")
    @classmethod
    def utc_exception(cls, value):
        return as_utc(value) if value is not None else None


class ReconcileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_id: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=10, max_length=2000)
    confirmed_vehicle_offsite: StrictBool


class AuditResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    request_id: str
    session_id: str
    actor: str
    reason: str
    confirmed_vehicle_offsite: bool
    outcome: str
    outcome_code: str
    before_status: str | None
    after_status: str | None
    sensor_status: str | None
    sensor_seen_at: datetime | None
    created_at: datetime

    @field_validator("sensor_seen_at", "created_at")
    @classmethod
    def utc_timestamps(cls, value):
        return as_utc(value) if value is not None else None


class GateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    logical_state: Literal["UNKNOWN", "OPEN", "CLOSED"]


class GateCommandRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    idempotency_key: str = Field(min_length=1, max_length=100)
    action: Literal["OPEN", "CLOSE"]
    session_id: str | None = Field(default=None, min_length=1, max_length=36)

    @model_validator(mode="after")
    def session_required_for_open(self):
        if (self.action == "OPEN") != (self.session_id is not None):
            raise ValueError("OPEN requires a session_id; CLOSE must omit it")
        return self


class GateAckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accepted: StrictBool


class GateCommandResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    gate_id: str
    session_id: str | None
    idempotency_key: str
    actor: str
    action: str
    status: str
    created_at: datetime
    expires_at: datetime
    acknowledged_at: datetime | None
    acknowledged_by: str | None

    @field_validator("created_at", "expires_at", "acknowledged_at")
    @classmethod
    def utc_timestamps(cls, value):
        return as_utc(value) if value is not None else None

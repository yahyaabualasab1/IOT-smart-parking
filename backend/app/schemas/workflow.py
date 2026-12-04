from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.vehicle import normalize_plate
from app.time import as_utc


class PlateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plate_number: str = Field(min_length=1, max_length=100)

    @field_validator("plate_number")
    @classmethod
    def normalized_plate(cls, value):
        return normalize_plate(value)


class PassageRequest(PlateRequest):
    session_id: str = Field(min_length=1, max_length=36)


class SensorStatus(StrEnum):
    EMPTY = "EMPTY"
    OCCUPIED = "OCCUPIED"
    UNKNOWN = "UNKNOWN"


class SensorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sensor_status: SensorStatus


class AvailabilityResponse(BaseModel):
    id: str
    sensor_status: str
    operational_status: str
    reserved: bool
    available: bool
    reason: str
    last_seen_at: datetime | None

    @field_validator("last_seen_at")
    @classmethod
    def utc_timestamp(cls, value):
        return as_utc(value) if value is not None else None


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: list[dict] | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.parking_session import SessionStatus
from app.time import as_utc


class VehicleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    plate_number: str
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def utc_timestamp(cls, value):
        return as_utc(value)


class ParkingSessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    vehicle_id: int
    space_id: str
    status: SessionStatus
    authorized_at: datetime
    entry_at: datetime | None
    exit_at: datetime | None
    parking_duration: int | None = Field(description="Elapsed parking time in seconds")
    fee: Decimal | None

    @field_validator("authorized_at", "entry_at", "exit_at")
    @classmethod
    def utc_timestamps(cls, value):
        return as_utc(value) if value is not None else None

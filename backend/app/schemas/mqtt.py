from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.schemas.workflow import SensorStatus


PREFIX = "parking/v1"
SPACES = ("P1", "P2", "P3", "P4")
GATES = ("entrance", "exit")
DEVICES = ("park-01", "gate-01")
SpaceId = Literal["P1", "P2", "P3", "P4"]
GateId = Literal["entrance", "exit"]


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    v: int = Field(strict=True, ge=1, le=1)


class Telemetry(Message):
    event_id: UUID
    device_id: Literal["park-01"]
    space_id: SpaceId
    observed_at_ms: int = Field(strict=True, ge=1, le=253402300799000)
    sensor_status: SensorStatus


class GateAck(Message):
    command_id: UUID
    device_id: Literal["gate-01"]
    gate_id: GateId
    accepted: StrictBool


class DeviceHeartbeat(Message):
    device_id: Literal["park-01", "gate-01"]
    online: StrictBool


class GateInstruction(Message):
    command_id: UUID
    gate_id: GateId
    action: Literal["OPEN", "CLOSE"]
    created_at_ms: int = Field(strict=True, gt=0)
    expires_at_ms: int = Field(strict=True, gt=0)

    @model_validator(mode="after")
    def valid_expiration(self):
        if self.expires_at_ms <= self.created_at_ms:
            raise ValueError("Gate command expiry must follow its creation time")
        return self


class LedInstruction(Message):
    space_id: SpaceId
    available: StrictBool
    reason: str = Field(min_length=1, max_length=64)
    valid_until_ms: int = Field(strict=True, gt=0)


class DeviceConnectivity(BaseModel):
    online: bool
    last_seen_at: datetime | None


class MqttStatus(BaseModel):
    enabled: bool
    broker_connected: bool
    devices: dict[str, DeviceConnectivity]

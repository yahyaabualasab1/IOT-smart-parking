from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.hardening import GateCommandResponse
from app.schemas.parking import ParkingSessionResponse


CameraDirection = Literal["entrance", "exit"]


class RecognitionResult(BaseModel):
    capture_id: str
    camera_id: str
    plate_number: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    status: Literal["RECOGNIZED", "NO_MATCH", "LOW_CONFIDENCE", "AMBIGUOUS", "UNAVAILABLE"]
    source: Literal["mock", "real", "disabled"]
    processing_ms: float = Field(ge=0)
    timestamp: datetime


class AuthorizationFailure(BaseModel):
    code: str
    message: str


class CameraCaptureResponse(BaseModel):
    capture_id: str
    camera_id: str
    timestamp: datetime
    recognition: RecognitionResult
    session: ParkingSessionResponse | None = None
    gate_command: GateCommandResponse | None = None
    authorization_error: AuthorizationFailure | None = None

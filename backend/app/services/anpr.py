from dataclasses import dataclass
from datetime import datetime
from time import perf_counter
from typing import Protocol

from app.models.vehicle import normalize_plate
from app.schemas.camera import RecognitionResult
from app.services.errors import ParkingError
from app.services.parking import utcnow


@dataclass(frozen=True)
class CaptureContext:
    capture_id: str
    camera_id: str
    timestamp: datetime


class PlateRecognizer(Protocol):
    def recognize(self, jpeg: bytes, capture: CaptureContext) -> RecognitionResult: ...


class MockANPR:
    """Return the supplied development plate without interpreting image pixels."""

    def __init__(self, plate: str | None):
        try:
            self.plate = normalize_plate(plate) if plate is not None else None
        except ValueError as error:
            raise ParkingError("INVALID_MOCK_PLATE", str(error), 422) from error

    def recognize(self, jpeg: bytes, capture: CaptureContext) -> RecognitionResult:
        started = perf_counter()
        return RecognitionResult(
            capture_id=capture.capture_id,
            camera_id=capture.camera_id,
            timestamp=utcnow(),
            plate_number=self.plate,
            confidence=1.0 if self.plate else None,
            status="RECOGNIZED" if self.plate else "NO_MATCH",
            source="mock",
            processing_ms=round((perf_counter() - started) * 1000, 2),
        )


class DisabledANPR:
    def recognize(self, jpeg: bytes, capture: CaptureContext) -> RecognitionResult:
        return RecognitionResult(
            capture_id=capture.capture_id,
            camera_id=capture.camera_id,
            timestamp=utcnow(),
            status="UNAVAILABLE",
            source="disabled",
            processing_ms=0,
        )

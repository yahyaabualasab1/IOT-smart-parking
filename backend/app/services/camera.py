from io import BytesIO
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.database import BASE_DIR
from app.models import CameraCapture
from app.models.vehicle import normalize_plate
from app.schemas.camera import AuthorizationFailure, CameraCaptureResponse, CameraDirection
from app.schemas.hardening import GateCommandRequest
from app.services.anpr import CaptureContext, PlateRecognizer
from app.services.errors import ParkingError
from app.services.gates import GateService
from app.services.parking import utcnow
from app.services.transaction import reservation_transaction


def validate_jpeg(jpeg: bytes, settings: Settings) -> None:
    try:
        from PIL import Image
    except ImportError as error:
        raise ParkingError("CAMERA_DECODER_UNAVAILABLE", "Camera JPEG decoder is unavailable", 503) from error
    try:
        with Image.open(BytesIO(jpeg), formats=["JPEG"]) as image:
            if not (0 < image.width <= settings.camera_max_width and 0 < image.height <= settings.camera_max_height):
                raise ParkingError("IMAGE_DIMENSIONS_EXCEEDED", "JPEG dimensions exceed configured limits", 413)
            image.load()
    except Image.DecompressionBombError as error:
        raise ParkingError("IMAGE_DIMENSIONS_EXCEEDED", "JPEG dimensions exceed configured limits", 413) from error
    except (OSError, SyntaxError, ValueError) as error:
        raise ParkingError("INVALID_JPEG", "Body is not a decodable JPEG image", 422) from error


class CameraService:
    def __init__(self, db: Session, settings: Settings, recognizer: PlateRecognizer, *, sensor_freshness=None):
        self.db = db
        self.gates = GateService(db, settings, sensor_freshness=sensor_freshness)
        self.recognizer = recognizer
        self.settings = settings

    def capture(self, direction: CameraDirection, camera_id: str, request_id: str,
                jpeg: bytes) -> tuple[int, CameraCaptureResponse]:
        if self.settings.anpr_mode == "MOCK":
            database = self.db.get_bind().engine.url.database
            production = BASE_DIR / "smart_parking.db"
            if database and database != ":memory:":
                path = Path(database).resolve()
                if path == production.resolve() or (path.exists() and production.exists() and path.samefile(production)):
                    raise ParkingError("MOCK_DATABASE_FORBIDDEN", "Mock ANPR requires an isolated database", 403)
        capture = CaptureContext(str(uuid4()), camera_id, utcnow())
        validate_jpeg(jpeg, self.settings)
        with reservation_transaction(self.db):
            duplicate = self.db.scalar(select(CameraCapture.id).where(
                CameraCapture.camera_id == camera_id, CameraCapture.request_id == request_id,
            ))
            if duplicate is not None:
                raise ParkingError("DUPLICATE_CAPTURE", f"Capture already received as {duplicate}")
            self.db.add(CameraCapture(
                id=capture.capture_id, camera_id=camera_id,
                request_id=request_id, captured_at=capture.timestamp,
            ))
        # Record the request once before doing CPU work, without holding a SQLite
        # writer lock while the model loads or runs.
        recognition = self.recognizer.recognize(jpeg, capture)
        result = CameraCaptureResponse(
            capture_id=capture.capture_id, camera_id=camera_id,
            timestamp=capture.timestamp, recognition=recognition,
        )
        if recognition.status != "RECOGNIZED" or recognition.plate_number is None:
            return 201, result
        try:
            result.session, result.gate_command = self._authorize(direction, capture, recognition.plate_number)
        except ParkingError as error:
            result.authorization_error = AuthorizationFailure(code=error.code, message=error.message)
            return error.status_code, result
        return 201, result

    def _authorize(self, direction: CameraDirection, capture: CaptureContext, plate: str):
        try:
            plate = normalize_plate(plate)
        except ValueError as error:
            raise ParkingError("INVALID_PLATE", str(error), 422) from error
        # The parking authorization and its logical OPEN remain atomic.
        with reservation_transaction(self.db):
            authorize = (self.gates.authorize_entry_in_transaction if direction == "entrance"
                         else self.gates.authorize_exit_in_transaction)
            session = authorize(plate)
            command = self.gates.issue_in_transaction(
                direction,
                GateCommandRequest(action="OPEN", session_id=session.id,
                                   idempotency_key=f"camera:{capture.capture_id}"),
                capture.camera_id,
            )
            return session, command

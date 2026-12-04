from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.workflows import ERROR_RESPONSES, mqtt_sensor_freshness
from app.config import CAMERA_IDS, Role
from app.db.database import get_db
from app.schemas.camera import CameraCaptureResponse, CameraDirection
from app.schemas.workflow import ErrorResponse
from app.security import Principal, require_roles
from app.services.anpr import DisabledANPR, MockANPR
from app.services.camera import CameraService
from app.services.errors import ParkingError


router = APIRouter(prefix="/api/v1/cameras", tags=["Cameras"], responses={
    **ERROR_RESPONSES, 413: ERROR_RESPONSES[422], 415: ERROR_RESPONSES[422],
})
camera_access = require_roles(Role.CAMERA)
business_replies = {
    code: {"model": CameraCaptureResponse | ErrorResponse}
    for code in (404, 409, 422, 503)
}


async def read_jpeg(request: Request, max_bytes: int) -> bytes:
    media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media_type != "image/jpeg":
        raise ParkingError("UNSUPPORTED_MEDIA_TYPE", "Send a raw image/jpeg request body", 415)
    declared_size = request.headers.get("content-length")
    if declared_size is not None:
        try:
            size = int(declared_size)
        except ValueError:
            size = -1
        if size < 0:
            raise ParkingError("INVALID_CONTENT_LENGTH", "Invalid Content-Length", 422)
        if size > max_bytes:
            raise ParkingError("IMAGE_TOO_LARGE", "JPEG exceeds the configured byte limit", 413)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > max_bytes:
            raise ParkingError("IMAGE_TOO_LARGE", "JPEG exceeds the configured byte limit", 413)
        body.extend(chunk)
    return bytes(body)


@router.post("/{direction}/capture", response_model=CameraCaptureResponse, status_code=201,
             responses=business_replies,
             openapi_extra={"requestBody": {"required": True, "content": {
                 "image/jpeg": {"schema": {"type": "string", "format": "binary"}},
             }}})
async def capture(
    direction: CameraDirection, request: Request, response: Response,
    camera_id: Annotated[str, Header(alias="X-Camera-Id", min_length=1, max_length=64)],
    request_id: Annotated[UUID, Header(alias="X-Capture-Id")],
    mock_plate: Annotated[str | None, Header(alias="X-Mock-Plate", max_length=64)] = None,
    principal: Principal = Depends(camera_access),
    db: Session = Depends(get_db),
):
    if camera_id != principal.name or camera_id != CAMERA_IDS[direction]:
        raise ParkingError("CAMERA_FORBIDDEN", "Camera identity does not match the authenticated direction", 403)
    settings = request.app.state.settings
    mock_enabled = settings.anpr_mode == "MOCK" and settings.environment in {"development", "test"}
    if mock_plate is not None and not mock_enabled:
        raise ParkingError("MOCK_ANPR_DISABLED", "Mock ANPR is disabled in this environment", 403)
    if mock_enabled:
        recognizer = MockANPR(mock_plate)
    else:
        recognizer = request.app.state.real_anpr or DisabledANPR()
    jpeg = await read_jpeg(request, settings.camera_max_bytes)
    response.status_code, result = await run_in_threadpool(
        CameraService(db, settings, recognizer, sensor_freshness=mqtt_sensor_freshness(request)).capture,
        direction, camera_id, str(request_id), jpeg,
    )
    response.headers["Cache-Control"] = "no-store"
    return result

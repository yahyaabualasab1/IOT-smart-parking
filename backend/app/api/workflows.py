from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.schemas.parking import ParkingSessionResponse
from app.schemas.workflow import AvailabilityResponse, ErrorResponse, PassageRequest, PlateRequest
from app.services.availability import get_availability
from app.services.parking import ParkingService
from app.security import admin_access, operator_access, passage_access

ERROR_RESPONSES = {code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 422, 500, 503)}
entry_router = APIRouter(prefix="/api/v1/entry", tags=["Parking Entry"], responses=ERROR_RESPONSES)
exit_router = APIRouter(prefix="/api/v1/exit", tags=["Parking Exit"], responses=ERROR_RESPONSES)
parking_router = APIRouter(prefix="/api/v1/parking", tags=["Parking Operations"], responses=ERROR_RESPONSES)


def mqtt_sensor_freshness(request: Request):
    bridge = request.app.state.mqtt_bridge
    return bridge.sensor_freshness if bridge is not None else None


def get_service(request: Request, db: Session = Depends(get_db)):
    return ParkingService(db, request.app.state.settings, sensor_freshness=mqtt_sensor_freshness(request))


@entry_router.post("/authorize", response_model=ParkingSessionResponse, status_code=201, dependencies=[Depends(operator_access)],
                   summary="Reserve an EMPTY, ACTIVE, unreserved space")
def authorize_entry(body: PlateRequest, service: ParkingService = Depends(get_service)):
    return service.authorize_entry(body.plate_number)


@entry_router.post("/confirm", response_model=ParkingSessionResponse, dependencies=[Depends(passage_access)],
                   summary="Confirm actual entrance passage (idempotent)")
def confirm_entry(body: PassageRequest, service: ParkingService = Depends(get_service)):
    return service.confirm_entry(body.session_id, body.plate_number)


@exit_router.post("/authorize", response_model=ParkingSessionResponse, dependencies=[Depends(operator_access)],
                  summary="Authorize exit for an entered vehicle; retain reservation")
def authorize_exit(body: PlateRequest, service: ParkingService = Depends(get_service)):
    return service.authorize_exit(body.plate_number)


@exit_router.post("/confirm", response_model=ParkingSessionResponse, dependencies=[Depends(passage_access)],
                  summary="Confirm exit passage and calculate duration/optional fee (idempotent)")
def confirm_exit(body: PassageRequest, service: ParkingService = Depends(get_service)):
    return service.confirm_exit(body.session_id, body.plate_number)


@parking_router.get("/availability", response_model=list[AvailabilityResponse])
def availability(request: Request, db: Session = Depends(get_db)):
    freshness = mqtt_sensor_freshness(request)
    return get_availability(db, freshness() if freshness is not None else None)


@parking_router.post("/expire-pending-entries", response_model=list[ParkingSessionResponse], dependencies=[Depends(admin_access)],
                     summary="Move timed-out entry authorizations to EXCEPTION without releasing resources")
def expire_pending_entries(service: ParkingService = Depends(get_service)):
    return service.expire_pending_entries()

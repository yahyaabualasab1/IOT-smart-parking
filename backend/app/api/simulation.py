from fastapi import APIRouter, Depends, Request

from app.api.hardening import get_gate_service
from app.api.workflows import ERROR_RESPONSES, get_service
from app.schemas.camera import CameraDirection
from app.schemas.hardening import GateCommandResponse
from app.schemas.parking import ParkingSessionResponse
from app.schemas.workflow import AvailabilityResponse, PassageRequest, PlateRequest, SensorRequest
from app.services.errors import ParkingError
from app.services.gates import GateService
from app.services.parking import ParkingService
from app.security import Principal, admin_access


def require_development(request: Request):
    if request.app.state.settings.environment != "development":
        raise ParkingError("NOT_FOUND", "Not found", 404)


router = APIRouter(prefix="/api/v1/simulate", tags=["Development Simulation"],
                   dependencies=[Depends(require_development), Depends(admin_access)], responses=ERROR_RESPONSES)


@router.put("/spaces/{space_id}/sensor", response_model=AvailabilityResponse)
def update_sensor(space_id: str, body: SensorRequest, service: ParkingService = Depends(get_service)):
    return service.update_sensor(space_id, body.sensor_status)


@router.post("/entry/arrival", response_model=ParkingSessionResponse, status_code=201)
def entry_arrival(body: PlateRequest, service: ParkingService = Depends(get_service)):
    return service.authorize_entry(body.plate_number)


@router.post("/entry/passage", response_model=ParkingSessionResponse)
def entry_passage(body: PassageRequest, service: ParkingService = Depends(get_service)):
    return service.confirm_entry(body.session_id, body.plate_number)


@router.post("/exit/arrival", response_model=ParkingSessionResponse)
def exit_arrival(body: PlateRequest, service: ParkingService = Depends(get_service)):
    return service.authorize_exit(body.plate_number)


@router.post("/exit/passage", response_model=ParkingSessionResponse)
def exit_passage(body: PassageRequest, service: ParkingService = Depends(get_service)):
    return service.confirm_exit(body.session_id, body.plate_number)


@router.post("/gates/{direction}/crossing-clear/{open_command_id}",
             response_model=GateCommandResponse, status_code=201,
             summary="Simulate clear crossing after a confirmed passage; create a logical CLOSE")
def crossing_clear(direction: CameraDirection, open_command_id: str,
                   principal: Principal = Depends(admin_access),
                   service: GateService = Depends(get_gate_service)):
    return service.simulate_crossing_clear(direction, open_command_id, principal.name)

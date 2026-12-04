from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.workflows import ERROR_RESPONSES
from app.db.database import get_db
from app.models import Gate, GateCommand, ParkingSession, ReconciliationAudit, SessionStatus
from app.schemas.hardening import AuditResponse, ExceptionResponse, GateAckRequest, GateCommandRequest, GateCommandResponse, GateResponse, ReconcileRequest
from app.security import Principal, admin_access, device_access, get_principal, operator_access, read_access, require_roles
from app.config import Role
from app.services.errors import ParkingError
from app.services.gates import GateService
from app.services.reconciliation import ReconciliationService

admin_router = APIRouter(prefix="/api/v1/admin", tags=["Administration"], dependencies=[Depends(admin_access)], responses=ERROR_RESPONSES)
gate_router = APIRouter(prefix="/api/v1/gates", tags=["Logical Gates"], responses=ERROR_RESPONSES)
auth_router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"], responses=ERROR_RESPONSES)


def get_gate_service(request: Request, db: Session = Depends(get_db)):
    return GateService(db, request.app.state.settings)


def get_reconciliation_service(request: Request, db: Session = Depends(get_db)):
    return ReconciliationService(db, request.app.state.settings)


@auth_router.get("/me")
def me(principal: Principal = Depends(get_principal)):
    return {"name": principal.name, "role": principal.role}


@admin_router.get("/exceptions", response_model=list[ExceptionResponse])
def exceptions(db: Session = Depends(get_db)):
    return db.scalars(select(ParkingSession).where(ParkingSession.status == SessionStatus.EXCEPTION).order_by(ParkingSession.authorized_at, ParkingSession.id)).all()


@admin_router.post("/exceptions/{session_id}/reconcile", response_model=AuditResponse,
                   summary="Cancel an exception only after fresh physical evidence and explicit offsite confirmation")
def reconcile(session_id: str, body: ReconcileRequest,
              principal: Principal = Depends(admin_access), service: ReconciliationService = Depends(get_reconciliation_service)):
    return service.reconcile(session_id, body, principal)


@admin_router.get("/reconciliation-audits", response_model=list[AuditResponse])
def audits(db: Session = Depends(get_db)):
    return db.scalars(select(ReconciliationAudit).order_by(ReconciliationAudit.created_at, ReconciliationAudit.id)).all()


@gate_router.get("", response_model=list[GateResponse], dependencies=[Depends(read_access)])
def gates(db: Session = Depends(get_db)):
    return db.scalars(select(Gate).order_by(Gate.id)).all()


@gate_router.post("/{gate_id}/commands", response_model=GateCommandResponse, status_code=201,
                  summary="Create an idempotent logical command; does not operate physical hardware")
def issue_command(gate_id: str, body: GateCommandRequest,
                  principal: Principal = Depends(operator_access), service: GateService = Depends(get_gate_service)):
    return service.issue(gate_id, body, principal.name)


@gate_router.get("/{gate_id}/commands/pending", response_model=list[GateCommandResponse], dependencies=[Depends(device_access)])
def pending_commands(gate_id: str, service: GateService = Depends(get_gate_service)):
    return service.pending(gate_id)


@gate_router.get("/commands/{command_id}", response_model=GateCommandResponse,
                 dependencies=[Depends(require_roles(Role.ADMIN, Role.OPERATOR, Role.DEVICE))])
def get_command(command_id: str, db: Session = Depends(get_db)):
    command = db.get(GateCommand, command_id)
    if command is None:
        raise ParkingError("COMMAND_NOT_FOUND", "Gate command not found", 404)
    return command


@gate_router.post("/commands/{command_id}/ack", response_model=GateCommandResponse,
                  summary="Acknowledge a logical command; not proof of physical barrier position or safe movement")
def acknowledge(command_id: str, body: GateAckRequest,
                principal: Principal = Depends(device_access), service: GateService = Depends(get_gate_service)):
    return service.acknowledge(command_id, body.accepted, principal.name)

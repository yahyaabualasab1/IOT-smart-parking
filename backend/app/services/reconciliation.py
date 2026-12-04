from sqlalchemy import select

from app.models import GateCommand, ParkingSession, ParkingSpace, ReconciliationAudit, SessionStatus
from app.models.parking_session import OPEN_SESSION_STATUSES
from app.schemas.hardening import AuditResponse, ReconcileRequest
from app.security import Principal
from app.services.errors import ParkingError
from app.services.parking import ParkingService
from app.services.transaction import reservation_transaction
from app.time import as_utc


class ReconciliationService(ParkingService):
    def reconcile(self, session_id: str, body: ReconcileRequest, principal: Principal):
        # Also enforce the role at the service boundary, not only in routing.
        if principal.role != "admin":
            raise ParkingError("FORBIDDEN", "Administrator role required", 403)
        with reservation_transaction(self.db):
            existing = self.db.scalar(select(ReconciliationAudit).where(ReconciliationAudit.request_id == body.request_id))
            if existing is not None:
                if (existing.actor, existing.session_id, existing.reason, existing.confirmed_vehicle_offsite) != (
                    principal.name, session_id, body.reason, body.confirmed_vehicle_offsite
                ):
                    raise ParkingError("IDEMPOTENCY_CONFLICT", "Request ID was already used for different reconciliation data")
                if existing.outcome != "RECONCILED":
                    raise ParkingError(existing.outcome_code, "Previously rejected reconciliation; use a new request ID after correcting evidence",
                                       404 if existing.outcome_code == "SESSION_NOT_FOUND" else 409)
                return AuditResponse.model_validate(existing)

            now = self._now()
            session = self.db.get(ParkingSession, session_id)
            space = self.db.get(ParkingSpace, session.space_id) if session else None
            audit = ReconciliationAudit(
                request_id=body.request_id, session_id=session_id, actor=principal.name,
                reason=body.reason, confirmed_vehicle_offsite=body.confirmed_vehicle_offsite,
                outcome="REJECTED", outcome_code="RECONCILIATION_REJECTED",
                before_status=session.status if session else None,
                after_status=session.status if session else None,
                sensor_status=space.sensor_status if space else None,
                sensor_seen_at=space.last_seen_at if space else None, created_at=now,
            )
            def reject(code, message, status=409):
                audit.outcome_code = code
                self.db.add(audit)
                raise ParkingError(code, message, status, preserve_changes=True)

            if session is None:
                reject("SESSION_NOT_FOUND", "Parking session not found", 404)
            if session.status != SessionStatus.EXCEPTION:
                reject("NOT_EXCEPTION", "Only unresolved exception sessions can be reconciled")
            if not body.confirmed_vehicle_offsite:
                reject("CONFIRMATION_REQUIRED", "Explicit confirmation that the vehicle is offsite is required")
            if space is None or space.sensor_status != "EMPTY":
                reject("PHYSICAL_STATE_UNSAFE", "Space must be physically confirmed EMPTY")
            threshold = max(as_utc(value) for value in
                            (session.authorized_at, session.entry_at, session.exit_at, session.exception_at) if value is not None)
            seen = as_utc(space.last_seen_at) if space.last_seen_at else None
            if (seen is None or seen <= threshold or seen > now or
                (now - seen).total_seconds() > self.settings.reconciliation_sensor_max_age_seconds):
                reject("FRESH_SENSOR_REQUIRED", "A recent EMPTY observation after the exception is required")
            conflict = self.db.scalar(select(ParkingSession.id).where(
                ParkingSession.id != session.id,
                ParkingSession.status.in_(OPEN_SESSION_STATUSES),
                ((ParkingSession.space_id == session.space_id) | (ParkingSession.vehicle_id == session.vehicle_id)),
            ).limit(1))
            if conflict:
                reject("RESERVATION_CONFLICT", "Another open session conflicts with this assignment")
            pending_gate = self.db.scalar(select(GateCommand.id).where(
                GateCommand.session_id == session.id, GateCommand.status == "PENDING"
            ).limit(1))
            if pending_gate:
                reject("GATE_COMMAND_PENDING", "Resolve or expire pending gate commands before reconciliation")
            # Cancellation records administrative resolution, never fabricated passage/fees.
            session.status = SessionStatus.CANCELLED
            audit.after_status = SessionStatus.CANCELLED
            audit.outcome = "RECONCILED"
            audit.outcome_code = "VEHICLE_CONFIRMED_OFFSITE"
            self.db.add(audit)
            self.db.flush()
            return AuditResponse.model_validate(audit)

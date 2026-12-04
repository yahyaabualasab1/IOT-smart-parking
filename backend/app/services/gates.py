from datetime import timedelta
from typing import Protocol

from sqlalchemy import select

from app.models import Gate, GateCommand, ParkingSession, SessionStatus
from app.schemas.hardening import GateCommandRequest, GateCommandResponse
from app.services.errors import ParkingError
from app.services.parking import ParkingService
from app.services.transaction import reservation_transaction
from app.time import as_utc


class GateCommandPort(Protocol):
    """Future transport adapters consume these logical commands, never bypassing safety interlocks."""
    def issue(self, gate_id: str, body: GateCommandRequest, actor: str) -> GateCommandResponse: ...
    def acknowledge(self, command_id: str, accepted: bool, actor: str) -> GateCommandResponse: ...
    def pending(self, gate_id: str) -> list[GateCommandResponse]: ...


class PhysicalSafetyInterlock(Protocol):
    """Device-local obstruction/emergency checks, independent of server permission.

    No implementation or hardware actuation is provided in this backend phase.
    A future transport must not treat a server command or ACK as this check.
    """
    def safe_to_move(self, gate_id: str, action: str) -> bool: ...


class GateService(ParkingService):
    def _command_response(self, command):
        self.db.flush()
        return GateCommandResponse.model_validate(command)

    def _expire_locked(self, now):
        commands = self.db.scalars(select(GateCommand).where(
            GateCommand.status == "PENDING", GateCommand.expires_at <= now
        )).all()
        for command in commands:
            command.status = "EXPIRED"
            self.db.get(Gate, command.gate_id).logical_state = "UNKNOWN"
        self.db.flush()
        return commands

    def _validate_open(self, gate_id, session_id, now):
        session = self.db.get(ParkingSession, session_id) if session_id else None
        expected = SessionStatus.PENDING_ENTRY if gate_id == "entrance" else SessionStatus.PENDING_EXIT
        if session is None or session.status != expected:
            raise ParkingError("GATE_NOT_AUTHORIZED", "Gate opening requires a matching authorized session")
        if gate_id == "entrance" and self._expired(session, now):
            raise ParkingError("GATE_NOT_AUTHORIZED", "Entry authorization has expired")
        if gate_id == "exit" and session.entry_at is None:
            raise ParkingError("GATE_NOT_AUTHORIZED", "Exit requires confirmed entry")
        return session

    def issue(self, gate_id: str, body: GateCommandRequest, actor: str):
        with reservation_transaction(self.db):
            return self.issue_in_transaction(gate_id, body, actor)

    def issue_in_transaction(self, gate_id: str, body: GateCommandRequest, actor: str):
        now = self._now()
        gate = self.db.get(Gate, gate_id)
        if gate is None:
            raise ParkingError("GATE_NOT_FOUND", "Gate not found", 404)
        self._expire_locked(now)
        previous = self.db.scalar(select(GateCommand).where(
            GateCommand.gate_id == gate_id, GateCommand.idempotency_key == body.idempotency_key
        ))
        if previous is not None:
            if (previous.action, previous.session_id, previous.actor) != (body.action, body.session_id, actor):
                raise ParkingError("IDEMPOTENCY_CONFLICT", "Command key was already used for different command data")
            return self._command_response(previous)
        pending = self.db.scalar(select(GateCommand.id).where(GateCommand.gate_id == gate_id, GateCommand.status == "PENDING"))
        if pending is not None:
            raise ParkingError("GATE_COMMAND_PENDING", "A gate command is already awaiting acknowledgement")
        expires = now + timedelta(seconds=self.settings.gate_command_ttl_seconds)
        if body.action == "OPEN":
            session = self._validate_open(gate_id, body.session_id, now)
            if gate_id == "entrance":
                expires = min(expires, as_utc(session.authorized_at) + timedelta(seconds=self.settings.pending_entry_timeout_seconds))
        command = GateCommand(gate_id=gate_id, session_id=body.session_id, actor=actor,
                              idempotency_key=body.idempotency_key, action=body.action,
                              status="PENDING", created_at=now, expires_at=expires)
        self.db.add(command)
        gate.logical_state = "UNKNOWN"
        return self._command_response(command)

    def simulate_crossing_clear(self, gate_id: str, open_command_id: str, actor: str):
        if self.settings.environment != "development":
            raise ParkingError("NOT_FOUND", "Not found", 404)
        with reservation_transaction(self.db):
            opened = self.db.get(GateCommand, open_command_id)
            if (opened is None or opened.gate_id != gate_id or opened.action != "OPEN"
                    or opened.status != "ACKNOWLEDGED"):
                raise ParkingError("GATE_NOT_OPEN", "An acknowledged OPEN command for this gate is required")
            session = self.db.get(ParkingSession, opened.session_id)
            if session is None:
                raise ParkingError("PASSAGE_NOT_CONFIRMED", "A session is required to simulate clear")
            passage_at = session.entry_at if gate_id == "entrance" else session.exit_at
            if passage_at is None or as_utc(passage_at) < as_utc(opened.created_at):
                raise ParkingError("PASSAGE_NOT_CONFIRMED", "Confirm the matching passage before simulating clear")
            body = GateCommandRequest(action="CLOSE", idempotency_key=f"sim-clear:{opened.id}")
            previous = self.db.scalar(select(GateCommand.id).where(
                GateCommand.gate_id == gate_id, GateCommand.idempotency_key == body.idempotency_key,
            ))
            if previous is None:
                latest_ack = self.db.scalar(select(GateCommand.id).where(
                    GateCommand.gate_id == gate_id, GateCommand.acknowledged_at.is_not(None),
                ).order_by(GateCommand.acknowledged_at.desc(), GateCommand.id.desc()).limit(1))
                if latest_ack != opened.id or self.db.get(Gate, gate_id).logical_state != "OPEN":
                    raise ParkingError("GATE_NOT_OPEN", "The referenced opening is no longer current")
            return self.issue_in_transaction(gate_id, body, actor)

    def acknowledge(self, command_id: str, accepted: bool, actor: str, *, gate_id: str | None = None):
        with reservation_transaction(self.db):
            now = self._now()
            self._expire_locked(now)
            command = self.db.get(GateCommand, command_id)
            if command is None or (gate_id is not None and command.gate_id != gate_id):
                raise ParkingError("COMMAND_NOT_FOUND", "Gate command not found", 404)
            if command.status in ("ACKNOWLEDGED", "REJECTED") and command.acknowledged_at is not None:
                if accepted != (command.status == "ACKNOWLEDGED"):
                    raise ParkingError("ACK_CONFLICT", "Acknowledgement conflicts with original outcome")
                return self._command_response(command)
            if command.status != "PENDING":
                raise ParkingError("COMMAND_EXPIRED", "Command is expired or no longer pending", preserve_changes=True)
            if accepted and command.action == "OPEN":
                try:
                    self._validate_open(command.gate_id, command.session_id, now)
                except ParkingError:
                    command.status = "REJECTED"
                    self.db.get(Gate, command.gate_id).logical_state = "UNKNOWN"
                    raise ParkingError("GATE_NOT_AUTHORIZED", "Session no longer permits opening", preserve_changes=True)
            command.status = "ACKNOWLEDGED" if accepted else "REJECTED"
            command.acknowledged_at = now
            command.acknowledged_by = actor
            self.db.get(Gate, command.gate_id).logical_state = (
                ("OPEN" if command.action == "OPEN" else "CLOSED") if accepted else "UNKNOWN"
            )
            return self._command_response(command)

    def pending(self, gate_id: str):
        with reservation_transaction(self.db):
            if self.db.get(Gate, gate_id) is None:
                raise ParkingError("GATE_NOT_FOUND", "Gate not found", 404)
            now = self._now()
            self._expire_locked(now)
            commands = self.db.scalars(select(GateCommand).where(GateCommand.gate_id == gate_id, GateCommand.status == "PENDING")).all()
            valid = []
            for command in commands:
                if command.action == "OPEN":
                    try:
                        self._validate_open(gate_id, command.session_id, now)
                    except ParkingError:
                        command.status = "REJECTED"
                        self.db.get(Gate, gate_id).logical_state = "UNKNOWN"
                        continue
                valid.append(self._command_response(command))
            return valid

    def expire_commands(self):
        with reservation_transaction(self.db):
            return [self._command_response(c) for c in self._expire_locked(self._now())]

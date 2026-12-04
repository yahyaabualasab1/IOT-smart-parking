from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


def new_id():
    return str(uuid4())


def now():
    return datetime.now(timezone.utc)


class Gate(Base):
    __tablename__ = "gates"
    __table_args__ = (
        CheckConstraint("id IN ('entrance','exit')", name="ck_gate_id"),
        CheckConstraint("logical_state IN ('UNKNOWN','OPEN','CLOSED')", name="ck_gate_state"),
    )
    id: Mapped[str] = mapped_column(String(10), primary_key=True)
    logical_state: Mapped[str] = mapped_column(String(10), default="UNKNOWN", nullable=False)


class GateCommand(Base):
    __tablename__ = "gate_commands"
    __table_args__ = (
        UniqueConstraint("gate_id", "idempotency_key", name="uq_gate_command_key"),
        Index("uq_gate_pending_command", "gate_id", unique=True, sqlite_where=text("status = 'PENDING'")),
        CheckConstraint("action IN ('OPEN','CLOSE')", name="ck_gate_command_action"),
        CheckConstraint("status IN ('PENDING','ACKNOWLEDGED','REJECTED','EXPIRED')", name="ck_gate_command_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    gate_id: Mapped[str] = mapped_column(ForeignKey("gates.id", ondelete="RESTRICT"), nullable=False)
    session_id: Mapped[str | None] = mapped_column(ForeignKey("parking_sessions.id", ondelete="RESTRICT"))
    idempotency_key: Mapped[str] = mapped_column(String(100), nullable=False)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="PENDING", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by: Mapped[str | None] = mapped_column(String(64))


class ReconciliationAudit(Base):
    __tablename__ = "reconciliation_audits"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    request_id: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    confirmed_vehicle_offsite: Mapped[bool] = mapped_column(nullable=False)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    outcome_code: Mapped[str] = mapped_column(String(50), nullable=False)
    before_status: Mapped[str | None] = mapped_column(String(20))
    after_status: Mapped[str | None] = mapped_column(String(20))
    sensor_status: Mapped[str | None] = mapped_column(String(20))
    sensor_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)

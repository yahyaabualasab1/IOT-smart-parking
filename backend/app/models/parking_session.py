from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy import CheckConstraint, DateTime, Enum, ForeignKey, Index, Numeric, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base

if TYPE_CHECKING:
    from app.models.vehicle import Vehicle
    from app.models.parking_space import ParkingSpace


class SessionStatus(StrEnum):
    PENDING_ENTRY = "PENDING_ENTRY"
    ACTIVE = "ACTIVE"
    PENDING_EXIT = "PENDING_EXIT"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    EXCEPTION = "EXCEPTION"


OPEN_SESSION_STATUSES = (
    SessionStatus.PENDING_ENTRY, SessionStatus.ACTIVE,
    SessionStatus.PENDING_EXIT, SessionStatus.EXCEPTION,
)
OPEN_SESSION_SQL = "status IN ('PENDING_ENTRY', 'ACTIVE', 'PENDING_EXIT', 'EXCEPTION')"


class ParkingSession(Base):
    __tablename__ = "parking_sessions"
    __table_args__ = (
        Index("uq_open_session_vehicle", "vehicle_id", unique=True, sqlite_where=text(OPEN_SESSION_SQL)),
        Index("uq_open_session_space", "space_id", unique=True, sqlite_where=text(OPEN_SESSION_SQL)),
        CheckConstraint("parking_duration IS NULL OR parking_duration >= 0", name="ck_session_duration"),
        CheckConstraint("fee IS NULL OR fee >= 0", name="ck_session_fee"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="RESTRICT"), nullable=False)
    space_id: Mapped[str] = mapped_column(ForeignKey("parking_spaces.id", ondelete="RESTRICT"), nullable=False)
    status: Mapped[SessionStatus] = mapped_column(
        Enum(SessionStatus, native_enum=False, create_constraint=True,
             validate_strings=True, name="session_status"),
        default=SessionStatus.PENDING_ENTRY, nullable=False,
    )
    authorized_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    entry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    exit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    exception_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    parking_duration: Mapped[int | None] = mapped_column()  # elapsed seconds
    fee: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    vehicle: Mapped["Vehicle"] = relationship(back_populates="sessions")
    space: Mapped["ParkingSpace"] = relationship(back_populates="sessions")

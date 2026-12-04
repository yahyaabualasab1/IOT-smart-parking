from datetime import datetime, timezone
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base

if TYPE_CHECKING:
    from app.models.parking_session import ParkingSession


class ParkingSpace(Base):
    __tablename__ = "parking_spaces"

    sessions: Mapped[list["ParkingSession"]] = relationship(
        back_populates="space", passive_deletes="all"
    )

    id: Mapped[str] = mapped_column(String(10), primary_key=True)
    sensor_id: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    sensor_status: Mapped[str] = mapped_column(
        String(20), default="UNKNOWN", nullable=False
    )
    operational_status: Mapped[str] = mapped_column(
        String(20), default="ACTIVE", nullable=False
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    mqtt_received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

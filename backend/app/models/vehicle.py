from datetime import datetime, timezone
import re
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.db.database import Base

if TYPE_CHECKING:
    from app.models.parking_session import ParkingSession


def normalize_plate(value: str) -> str:
    normalized = re.sub(r"[\s-]+", "", value).upper()
    if not re.fullmatch(r"[A-Z0-9]{1,20}", normalized):
        raise ValueError("Plate must contain 1-20 ASCII letters or digits")
    return normalized


class Vehicle(Base):
    __tablename__ = "vehicles"
    __table_args__ = (
        CheckConstraint(
            "length(plate_number) BETWEEN 1 AND 20 "
            "AND plate_number NOT GLOB '*[^A-Z0-9]*'",
            name="ck_vehicles_normalized_plate",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    plate_number: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    sessions: Mapped[list["ParkingSession"]] = relationship(
        back_populates="vehicle", passive_deletes="all"
    )

    @validates("plate_number")
    def normalize_plate(self, _, value: str) -> str:
        return normalize_plate(value)

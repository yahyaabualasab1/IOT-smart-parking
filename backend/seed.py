from sqlalchemy import select

from app.db.database import SessionLocal
from app.models.parking_space import ParkingSpace


def seed_parking_spaces():
    with SessionLocal() as db:
        for number in range(1, 5):
            space_id = f"P{number}"
            existing = db.scalar(
                select(ParkingSpace).where(ParkingSpace.id == space_id)
            )
            if existing is None:
                db.add(
                    ParkingSpace(
                        id=space_id,
                        sensor_id=f"ultrasonic-{number}",
                        sensor_status="UNKNOWN",
                        operational_status="ACTIVE",
                    )
                )
        # Remove the obsolete spaces from the backend inventory.
        for number in range(5, 7):
            existing = db.get(ParkingSpace, f"P{number}")
            if existing is not None:
                db.delete(existing)
        db.commit()

    print("Parking spaces P1-P4 initialized; P5 and P6 removed if present.")


if __name__ == "__main__":
    seed_parking_spaces()

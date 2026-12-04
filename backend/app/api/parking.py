from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.models.parking_space import ParkingSpace


router = APIRouter(prefix="/api/v1/spaces", tags=["Parking Spaces"])


def serialize_space(space: ParkingSpace):
    return {
        "id": space.id,
        "sensor_id": space.sensor_id,
        "sensor_status": space.sensor_status,
        "operational_status": space.operational_status,
        "last_seen_at": space.last_seen_at,
        "updated_at": space.updated_at,
    }


@router.get("")
def get_all_spaces(db: Session = Depends(get_db)):
    spaces = db.scalars(
        select(ParkingSpace).order_by(ParkingSpace.id)
    ).all()
    return [serialize_space(space) for space in spaces]


@router.get("/{space_id}")
def get_space(space_id: str, db: Session = Depends(get_db)):
    space = db.get(ParkingSpace, space_id.upper())
    if space is None:
        raise HTTPException(status_code=404, detail="Parking space not found")
    return serialize_space(space)

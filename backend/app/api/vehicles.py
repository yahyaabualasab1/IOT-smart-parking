from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.models.vehicle import Vehicle
from app.schemas.parking import VehicleResponse

router = APIRouter(prefix="/api/v1/vehicles", tags=["Vehicles"])


@router.get("", response_model=list[VehicleResponse])
def get_vehicles(db: Session = Depends(get_db)):
    return db.scalars(select(Vehicle).order_by(Vehicle.id)).all()

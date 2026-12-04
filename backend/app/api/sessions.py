from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.models.parking_session import OPEN_SESSION_STATUSES, ParkingSession
from app.schemas.parking import ParkingSessionResponse

router = APIRouter(prefix="/api/v1/sessions", tags=["Parking Sessions"])


@router.get("", response_model=list[ParkingSessionResponse])
def get_sessions(db: Session = Depends(get_db)):
    return db.scalars(select(ParkingSession).order_by(ParkingSession.authorized_at, ParkingSession.id)).all()


@router.get("/active", response_model=list[ParkingSessionResponse],
            description="All open sessions: PENDING_ENTRY, ACTIVE, PENDING_EXIT and EXCEPTION.")
def get_active_sessions(db: Session = Depends(get_db)):
    return db.scalars(select(ParkingSession).where(
        ParkingSession.status.in_(OPEN_SESSION_STATUSES)
    ).order_by(ParkingSession.authorized_at, ParkingSession.id)).all()


@router.get("/{session_id}", response_model=ParkingSessionResponse)
def get_session(session_id: str, db: Session = Depends(get_db)):
    session = db.get(ParkingSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Parking session not found")
    return session

from contextlib import contextmanager

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.services.errors import ParkingError


@contextmanager
def reservation_transaction(db: Session):
    """Own a fresh Session transaction; acquire SQLite's writer lock before reads."""
    if db.in_transaction():
        raise RuntimeError("Parking commands require a session without an existing transaction")
    try:
        db.execute(text("BEGIN IMMEDIATE"))
        pending_error = None
        try:
            yield
        except ParkingError as error:
            if not error.preserve_changes:
                raise
            pending_error = error
        db.commit()
        if pending_error is not None:
            raise pending_error
    except ParkingError:
        db.rollback()
        raise
    except IntegrityError as error:
        db.rollback()
        raise ParkingError("RESERVATION_CONFLICT", "Vehicle or space reservation conflicts with existing data") from error
    except OperationalError as error:
        db.rollback()
        if "locked" in str(error).lower() or "busy" in str(error).lower():
            raise ParkingError("DATABASE_BUSY", "Parking is busy; retry the request", 503) from error
        raise
    except Exception:
        db.rollback()
        raise

from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.main import create_app
from app.config import Settings, Role
from app.security import get_principal, Principal
from app.models import ParkingSpace

BACKEND = Path(__file__).resolve().parents[1]


def migration_config(url):
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return config


@pytest.fixture
def engine(tmp_path):
    url = "sqlite:///" + (tmp_path / "test.db").as_posix()
    command.upgrade(migration_config(url), "head")
    engine = create_engine(url, connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add_all([ParkingSpace(id=f"P{n}", sensor_id=f"ultrasonic-{n}") for n in range(1, 5)])
        db.commit()
    yield engine
    engine.dispose()


@pytest.fixture
def db(engine):
    with Session(engine) as session:
        yield session


@pytest.fixture
def client(engine):
    app = create_app(Settings(environment="test", timeout_worker_enabled=False))
    def override_db():
        with Session(engine) as session:
            yield session
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_principal] = lambda: Principal("test-admin", Role.ADMIN)
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()

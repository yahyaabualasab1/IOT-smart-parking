import sqlite3

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
import pytest

from app.db.database import Base
from conftest import migration_config


def test_migrated_schema_matches_models(engine):
    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []


def test_adopt_legacy_database_preserves_all_records(tmp_path):
    path = tmp_path / "legacy.db"
    url = "sqlite:///" + path.as_posix()
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE parking_spaces (
            id VARCHAR(10) NOT NULL PRIMARY KEY,
            sensor_id VARCHAR(50) NOT NULL UNIQUE,
            sensor_status VARCHAR(20) NOT NULL,
            operational_status VARCHAR(20) NOT NULL,
            last_seen_at DATETIME,
            updated_at DATETIME NOT NULL)""")
        for n in range(1, 5):
            db.execute("INSERT INTO parking_spaces VALUES (?, ?, 'UNKNOWN', 'ACTIVE', NULL, '2026-10-16 17:58:04.242997')", (f"P{n}", f"ultrasonic-{n}"))
        before = db.execute("SELECT * FROM parking_spaces ORDER BY id").fetchall()
        original_columns = db.execute("PRAGMA table_info(parking_spaces)").fetchall()
    config = migration_config(url)
    command.upgrade(config, "head")
    command.upgrade(config, "head")  # repeat safely
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT * FROM parking_spaces ORDER BY id").fetchall() == [row + (None,) for row in before]
        assert db.execute("PRAGMA table_info(parking_spaces)").fetchall()[:-1] == original_columns
        assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0005_mqtt_telemetry"
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    command.downgrade(config, "0001_parking_spaces")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT * FROM parking_spaces ORDER BY id").fetchall() == before
    command.upgrade(config, "head")


def test_unknown_legacy_schema_is_not_silently_stamped(tmp_path):
    path = tmp_path / "invalid.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE parking_spaces (id TEXT PRIMARY KEY)")
        db.execute("INSERT INTO parking_spaces VALUES ('P1')")
    with pytest.raises(RuntimeError, match="differs from baseline"):
        command.upgrade(migration_config("sqlite:///" + path.as_posix()), "head")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT * FROM parking_spaces").fetchall() == [("P1",)]
        assert not db.execute("SELECT name FROM sqlite_master WHERE name='vehicles'").fetchall()


def test_hardening_upgrade_preserves_existing_vehicle_and_session_rows(tmp_path):
    path = tmp_path / "existing_0002.db"
    config = migration_config("sqlite:///" + path.as_posix())
    command.upgrade(config, "0002_vehicles_sessions")
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO parking_spaces VALUES ('P1','ultrasonic-1','UNKNOWN','ACTIVE',NULL,'2026-10-16 17:00:00')")
        db.execute("INSERT INTO vehicles VALUES (17,'EXISTING17','2026-10-16 17:00:00')")
        db.execute("INSERT INTO parking_sessions VALUES ('existing-session',17,'P1','EXCEPTION','2026-10-16 17:00:00',NULL,NULL,NULL,NULL)")
        before = {table: db.execute('SELECT * FROM ' + table).fetchall() for table in ("parking_spaces", "vehicles", "parking_sessions")}
    command.upgrade(config, "head")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT * FROM parking_spaces").fetchall() == [
            row + (None,) for row in before["parking_spaces"]
        ]
        assert db.execute("SELECT * FROM vehicles").fetchall() == before["vehicles"]
        sessions = db.execute("SELECT * FROM parking_sessions").fetchall()
        assert [row[:-1] for row in sessions] == before["parking_sessions"]
        assert sessions[0][-1] is None
        assert db.execute("SELECT id,logical_state FROM gates ORDER BY id").fetchall() == [("entrance", "UNKNOWN"), ("exit", "UNKNOWN")]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    command.downgrade(config, "0002_vehicles_sessions")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT * FROM parking_sessions").fetchall() == before["parking_sessions"]

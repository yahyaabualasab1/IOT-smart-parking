from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

from run_dev import BACKEND, load_development_environment


@pytest.fixture(autouse=True)
def restore_environment(monkeypatch):
    # Track values load_dotenv may change without reading the real local .env.
    for key in ("PARKING_ENV", "PARKING_DATABASE_URL"):
        monkeypatch.setenv(key, "")
        monkeypatch.delenv(key, raising=False)


def test_loads_explicit_development_file_and_resolves_relative_database(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text("PARKING_ENV=development\nPARKING_DATABASE_URL=sqlite:///./test_dev.db\n")
    monkeypatch.setenv("PARKING_ENV", "production")
    load_development_environment(path)
    import os
    assert os.environ["PARKING_ENV"] == "development"
    assert Path(make_url(os.environ["PARKING_DATABASE_URL"]).database).resolve() == BACKEND / "test_dev.db"


@pytest.mark.parametrize("config", [
    "PARKING_ENV=production\nPARKING_DATABASE_URL=sqlite:///./dev.db\n",
    "PARKING_ENV=development\n",
    "PARKING_ENV=development\nPARKING_DATABASE_URL=sqlite:///./smart_parking.db\n",
    "PARKING_ENV=development\nPARKING_DATABASE_URL=sqlite:///:memory:\n",
])
def test_development_launcher_rejects_unsafe_configuration(tmp_path, config):
    path = tmp_path / ".env"
    path.write_text(config)
    with pytest.raises(ValueError):
        load_development_environment(path)


def test_development_launcher_requires_env_file(tmp_path):
    with pytest.raises(ValueError, match="missing"):
        load_development_environment(tmp_path / "missing.env")

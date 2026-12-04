"""Start local development explicitly, without falling back to production data."""
import argparse
import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import make_url

BACKEND = Path(__file__).resolve().parent


def load_development_environment(env_file: Path | None = None):
    path = env_file if env_file is not None else BACKEND / ".env"
    if not path.is_file():
        raise ValueError("Local .env file is missing")
    load_dotenv(path, override=True)
    if os.environ.get("PARKING_ENV") != "development":
        raise ValueError("Development mode must be explicitly configured")
    database_url = os.environ.get("PARKING_DATABASE_URL")
    if not database_url:
        raise ValueError("A separate development database must be configured")
    url = make_url(database_url)
    if url.drivername != "sqlite" or not url.database or url.database == ":memory:":
        raise ValueError("Configure a local SQLite development database")
    database = Path(url.database)
    if not database.is_absolute():
        database = BACKEND / database
    database = database.resolve()
    production = (BACKEND / "smart_parking.db").resolve()
    if database == production or (database.exists() and database.samefile(production)):
        raise ValueError("The development launcher cannot use the production database")
    # Resolve relative URLs against backend even when launched from another folder.
    os.environ["PARKING_DATABASE_URL"] = url.set(database=database.as_posix()).render_as_string(hide_password=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, help="Alternative local development configuration")
    parser.add_argument("--port", type=int, default=8000, help="Loopback HTTP port")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535")
    try:
        load_development_environment(args.env_file)
        from app.config import Settings
        settings = Settings.from_env()
        if not {"admin", "operator", "device", "viewer"}.issubset(p.role.value for p in settings.auth_principals):
            raise ValueError("Configure all four local development roles")
    except Exception:
        # Configuration/validation exceptions may include input; never print them.
        raise SystemExit("Invalid local development configuration; check backend/.env without sharing its contents.") from None
    import uvicorn
    uvicorn.run("app.main:app", host="127.0.0.1", port=args.port, reload=True,
                reload_dirs=[str(BACKEND / "app")])


if __name__ == "__main__":
    main()

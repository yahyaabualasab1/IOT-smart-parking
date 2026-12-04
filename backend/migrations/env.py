from alembic import context
from sqlalchemy import create_engine, pool

from app.db.database import Base, DATABASE_URL
import app.models  # register all mapped tables

config = context.config
target_metadata = Base.metadata
url = config.get_main_option("sqlalchemy.url") or DATABASE_URL


def run_migrations():
    if context.is_offline_mode():
        raise RuntimeError("Use online migrations so the existing parking-space schema can be validated")
    supplied_connection = config.attributes.get("connection")
    if supplied_connection is not None:
        context.configure(connection=supplied_connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
        return
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run_migrations()

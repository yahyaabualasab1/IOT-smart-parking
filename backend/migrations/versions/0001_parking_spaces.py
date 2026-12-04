"""Create or safely adopt the original parking_spaces table."""
from alembic import op
import sqlalchemy as sa

revision = "0001_parking_spaces"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("parking_spaces"):
        # Adopt only the known legacy schema. Never rewrite its table or rows.
        columns = {c["name"]: c for c in inspector.get_columns("parking_spaces")}
        expected = {
            "id": (sa.String, 10, False),
            "sensor_id": (sa.String, 50, False),
            "sensor_status": (sa.String, 20, False),
            "operational_status": (sa.String, 20, False),
            "last_seen_at": (sa.DateTime, None, True),
            "updated_at": (sa.DateTime, None, False),
        }
        valid = set(columns) == set(expected)
        for name, (kind, length, nullable) in expected.items():
            c = columns.get(name)
            valid = valid and c is not None and isinstance(c["type"], kind)
            if c is not None:
                valid = valid and c["nullable"] == nullable
                if length is not None:
                    valid = valid and getattr(c["type"], "length", None) == length
        valid = valid and inspector.get_pk_constraint("parking_spaces")["constrained_columns"] == ["id"]
        # SQLite reflection may omit inline UNIQUE declarations. Inspect the
        # actual non-partial unique indexes, including SQLite autoindexes.
        unique_sensor = False
        indexes = op.get_bind().execute(sa.text(
            'SELECT name FROM pragma_index_list(:table) WHERE "unique" = 1 AND partial = 0'
        ), {"table": "parking_spaces"}).scalars().all()
        for index in indexes:
            names = op.get_bind().execute(sa.text(
                'SELECT name FROM pragma_index_info(:index) ORDER BY seqno'
            ), {"index": index}).scalars().all()
            unique_sensor = unique_sensor or names == ["sensor_id"]
        valid = valid and unique_sensor
        if not valid:
            raise RuntimeError("Existing parking_spaces schema differs from baseline; no adoption performed")
        return
    op.create_table(
        "parking_spaces",
        sa.Column("id", sa.String(10), primary_key=True),
        sa.Column("sensor_id", sa.String(50), nullable=False, unique=True),
        sa.Column("sensor_status", sa.String(20), nullable=False),
        sa.Column("operational_status", sa.String(20), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    raise RuntimeError("The parking-space baseline cannot be removed automatically; preserve existing spaces")

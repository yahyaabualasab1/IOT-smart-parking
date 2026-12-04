"""Add vehicles and parking sessions with database-enforced open assignments."""
from alembic import op
import sqlalchemy as sa

revision = "0002_vehicles_sessions"
down_revision = "0001_parking_spaces"
branch_labels = None
depends_on = None

OPEN = sa.text("status IN ('PENDING_ENTRY', 'ACTIVE', 'PENDING_EXIT', 'EXCEPTION')")


def upgrade():
    op.create_table(
        "vehicles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("plate_number", sa.String(20), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("length(plate_number) BETWEEN 1 AND 20 AND plate_number NOT GLOB '*[^A-Z0-9]*'", name="ck_vehicles_normalized_plate"),
    )
    op.create_table(
        "parking_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("vehicle_id", sa.Integer(), sa.ForeignKey("vehicles.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("space_id", sa.String(10), sa.ForeignKey("parking_spaces.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("status", sa.Enum("PENDING_ENTRY", "ACTIVE", "PENDING_EXIT", "COMPLETED", "CANCELLED", "EXCEPTION", native_enum=False, create_constraint=True, name="session_status"), nullable=False),
        sa.Column("authorized_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("entry_at", sa.DateTime(timezone=True)),
        sa.Column("exit_at", sa.DateTime(timezone=True)),
        sa.Column("parking_duration", sa.Integer()),
        sa.Column("fee", sa.Numeric(10, 2)),
        sa.CheckConstraint("parking_duration IS NULL OR parking_duration >= 0", name="ck_session_duration"),
        sa.CheckConstraint("fee IS NULL OR fee >= 0", name="ck_session_fee"),
    )
    op.create_index("uq_open_session_vehicle", "parking_sessions", ["vehicle_id"], unique=True, sqlite_where=OPEN)
    op.create_index("uq_open_session_space", "parking_sessions", ["space_id"], unique=True, sqlite_where=OPEN)


def downgrade():
    op.drop_index("uq_open_session_space", table_name="parking_sessions")
    op.drop_index("uq_open_session_vehicle", table_name="parking_sessions")
    op.drop_table("parking_sessions")
    op.drop_table("vehicles")

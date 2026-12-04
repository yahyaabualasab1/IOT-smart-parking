"""Exception audit trail and logical gate commands; preserve existing records."""
from alembic import op
import sqlalchemy as sa

revision = "0003_backend_hardening"
down_revision = "0002_vehicles_sessions"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("parking_sessions", sa.Column("exception_at", sa.DateTime(timezone=True)))
    op.create_table("gates",
        sa.Column("id", sa.String(10), primary_key=True),
        sa.Column("logical_state", sa.String(10), nullable=False),
        sa.CheckConstraint("id IN ('entrance','exit')", name="ck_gate_id"),
        sa.CheckConstraint("logical_state IN ('UNKNOWN','OPEN','CLOSED')", name="ck_gate_state"))
    op.bulk_insert(sa.table("gates", sa.column("id", sa.String), sa.column("logical_state", sa.String)),
                   [{"id": "entrance", "logical_state": "UNKNOWN"}, {"id": "exit", "logical_state": "UNKNOWN"}])
    op.create_table("gate_commands",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("gate_id", sa.String(10), sa.ForeignKey("gates.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("session_id", sa.String(36), sa.ForeignKey("parking_sessions.id", ondelete="RESTRICT")),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("action", sa.String(10), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True)),
        sa.Column("acknowledged_by", sa.String(64)),
        sa.UniqueConstraint("gate_id", "idempotency_key", name="uq_gate_command_key"),
        sa.CheckConstraint("action IN ('OPEN','CLOSE')", name="ck_gate_command_action"),
        sa.CheckConstraint("status IN ('PENDING','ACKNOWLEDGED','REJECTED','EXPIRED')", name="ck_gate_command_status"))
    op.create_index("uq_gate_pending_command", "gate_commands", ["gate_id"], unique=True, sqlite_where=sa.text("status = 'PENDING'"))
    op.create_table("reconciliation_audits",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("request_id", sa.String(100), nullable=False, unique=True),
        sa.Column("session_id", sa.String(36), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("confirmed_vehicle_offsite", sa.Boolean, nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("outcome_code", sa.String(50), nullable=False),
        sa.Column("before_status", sa.String(20)),
        sa.Column("after_status", sa.String(20)),
        sa.Column("sensor_status", sa.String(20)),
        sa.Column("sensor_seen_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    # No application/API path may rewrite or remove reconciliation history.
    for action in ("UPDATE", "DELETE"):
        op.execute(f"CREATE TRIGGER audit_no_{action.lower()} BEFORE {action} ON reconciliation_audits BEGIN SELECT RAISE(ABORT, 'reconciliation audit is append-only'); END")


def downgrade():
    op.execute("DROP TRIGGER audit_no_update")
    op.execute("DROP TRIGGER audit_no_delete")
    op.drop_table("reconciliation_audits")
    op.drop_index("uq_gate_pending_command", table_name="gate_commands")
    op.drop_table("gate_commands")
    op.drop_table("gates")
    op.drop_column("parking_sessions", "exception_at")

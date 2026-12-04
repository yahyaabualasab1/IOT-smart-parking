"""Store MQTT telemetry freshness and recent event identifiers."""
from alembic import op
import sqlalchemy as sa

revision = "0005_mqtt_telemetry"
down_revision = "0004_camera_captures"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("parking_spaces", sa.Column("mqtt_received_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "mqtt_telemetry_receipts",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_mqtt_telemetry_receipts_received_at", "mqtt_telemetry_receipts", ["received_at"])


def downgrade():
    op.drop_index("ix_mqtt_telemetry_receipts_received_at", table_name="mqtt_telemetry_receipts")
    op.drop_table("mqtt_telemetry_receipts")
    op.drop_column("parking_spaces", "mqtt_received_at")

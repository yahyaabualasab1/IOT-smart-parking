"""Record camera capture IDs for durable deduplication without storing images."""
from alembic import op
import sqlalchemy as sa

revision = "0004_camera_captures"
down_revision = "0003_backend_hardening"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "camera_captures",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("camera_id", sa.String(64), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("camera_id", "request_id", name="uq_camera_capture_request"),
    )


def downgrade():
    op.drop_table("camera_captures")

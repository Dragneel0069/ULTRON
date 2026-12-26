"""Keep simulated and legacy shadow results ineligible for deployment."""

import sqlalchemy as sa
from alembic import context, op

revision = "0002_forward_evidence"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if context.config.attributes.get("ultron_db_scope", "all") in ("lab", "all"):
        op.add_column("shadow_evaluations", sa.Column("forward_config_sha256", sa.String(64), nullable=True))


def downgrade() -> None:
    if context.config.attributes.get("ultron_db_scope", "all") in ("lab", "all"):
        op.drop_column("shadow_evaluations", "forward_config_sha256")

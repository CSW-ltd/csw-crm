"""Geozona huquqlari (G1b-2, 2026-12-23): geozone_rules — tugun (papka) yoki bitta geozona × xodim (NULL — barcha dispetcherlar)
× amal × ruxsat / taqiq, qamrovi bilan. «Merosdan» — yozuv yo'q.

Revision ID: 0076
Revises: 0075
"""
import sqlalchemy as sa
from alembic import op

revision = "0076"
down_revision = "0075"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "geozone_rules",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("rule_key", sa.String(60), nullable=False),
        sa.Column("folder_id", sa.Integer, sa.ForeignKey("geozone_folders.id", ondelete="CASCADE"), nullable=True),
        sa.Column("geozone_id", sa.Integer, sa.ForeignKey("geozones.id", ondelete="CASCADE"), nullable=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("action", sa.String(10), nullable=False),
        sa.Column("allow", sa.Boolean, nullable=False),
        sa.Column("scope", sa.String(10), nullable=False, server_default="both"),
        sa.Column("created_by_id", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("rule_key", name="uq_geozone_rules_rule_key"),
    )
    op.create_index("ix_geozone_rules_folder_id", "geozone_rules", ["folder_id"])
    op.create_index("ix_geozone_rules_geozone_id", "geozone_rules", ["geozone_id"])


def downgrade() -> None:
    op.drop_table("geozone_rules")

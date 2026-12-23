"""Hisobotlar (G3, 2026-12-23): gps_reports — SmartGPS shablonini bajarish navbati va natijasi (siqilgan, 30 kun).

Revision ID: 0080
Revises: 0079
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import MEDIUMBLOB

revision = "0080"
down_revision = "0079"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "gps_reports",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("district_id", sa.Integer, sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("template", sa.String(200), nullable=False),
        sa.Column("target", sa.Text, nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("t_from", sa.Integer, nullable=False),
        sa.Column("t_to", sa.Integer, nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="queued"),
        sa.Column("done", sa.Integer, nullable=False, server_default="0"),
        sa.Column("total", sa.Integer, nullable=False, server_default="0"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("rows", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error", sa.String(300), nullable=True),
        sa.Column("data", sa.LargeBinary().with_variant(MEDIUMBLOB(), "mysql"), nullable=True),
        sa.Column("requested_by_id", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("started_at", sa.DateTime, nullable=True),
        sa.Column("finished_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_gps_reports_status", "gps_reports", ["status", "id"])
    op.create_index("ix_gps_reports_district", "gps_reports", ["district_id", "id"])


def downgrade() -> None:
    op.drop_table("gps_reports")

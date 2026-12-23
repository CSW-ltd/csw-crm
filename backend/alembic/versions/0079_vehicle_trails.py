"""Treklar (G2, 2026-12-23): vehicle_trail_days — mashinaning to'liq kunlik izi (00:00–24:00, barcha GPS xabarlari, siqilgan, 13 oy).
Texnika hisobidagi smena izidan (vehicle_day_tracks) alohida — hisobotlar o'zgarmaydi.

Revision ID: 0079
Revises: 0078
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import MEDIUMBLOB

revision = "0079"
down_revision = "0078"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "vehicle_trail_days",
        sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("day", sa.Date, primary_key=True),
        sa.Column("district_id", sa.Integer, sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("n", sa.Integer, nullable=False, server_default="0"),
        sa.Column("last_ts", sa.Integer, nullable=True),
        sa.Column("data", sa.LargeBinary().with_variant(MEDIUMBLOB(), "mysql"), nullable=True),
        sa.Column("final", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("tries", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error", sa.String(300), nullable=True),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_vehicle_trail_days_district_day", "vehicle_trail_days", ["district_id", "day"])
    op.create_index("ix_vehicle_trail_days_day", "vehicle_trail_days", ["day"])


def downgrade() -> None:
    op.drop_table("vehicle_trail_days")

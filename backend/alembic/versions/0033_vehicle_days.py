"""GPS PR-F: texnika kunlik hisoboti (vehicle_days) va turib qolgan kunlar (vehicle_idle) — gps-worker yozadi.

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-03 14:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision = '0033'
down_revision = '0032'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "vehicle_days",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("district_id", sa.Integer(), sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), sa.ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("has_gps", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("went", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("shift_start", sa.DateTime(), nullable=True),
        sa.Column("shift_end", sa.DateTime(), nullable=True),
        sa.Column("shift_open", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("report", sa.Text(), nullable=False),
        sa.Column("timeline", sa.Text().with_variant(mysql.MEDIUMTEXT(), "mysql"), nullable=False),
        sa.Column("error", sa.String(300), nullable=True),
        sa.Column("computed_at", sa.DateTime(), nullable=False),
        sa.Column("final", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("day", "vehicle_id", name="uq_vehicle_days_day_vehicle"),
    )
    op.create_index("ix_vehicle_days_district_id", "vehicle_days", ["district_id"])
    op.create_index("ix_vehicle_days_day", "vehicle_days", ["day"])
    op.create_table(
        "vehicle_idle",
        sa.Column("vehicle_id", sa.Integer(), sa.ForeignKey("vehicles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("last_move", sa.Date(), nullable=True),
        sa.Column("checked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("manual_date", sa.Date(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("vehicle_idle")
    op.drop_index("ix_vehicle_days_day", table_name="vehicle_days")
    op.drop_index("ix_vehicle_days_district_id", table_name="vehicle_days")
    op.drop_table("vehicle_days")

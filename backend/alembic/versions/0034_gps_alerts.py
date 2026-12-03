"""GPS PR-G1: ogohlantirishlar (gps_alerts) va mashina holati oraliqlari (coverage_vehicles.segments) — gps-worker yozadi.

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-03 18:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision = '0034'
down_revision = '0033'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "gps_alerts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("district_id", sa.Integer(), sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("key", sa.String(60), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), sa.ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=True),
        sa.Column("mahalla_id", sa.Integer(), sa.ForeignKey("mahallas.id", ondelete="CASCADE"), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("ended_at", sa.DateTime(), nullable=True),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("acked_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("acked_at", sa.DateTime(), nullable=True),
        sa.Column("ack_note", sa.String(300), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("district_id", "day", "key", name="uq_gps_alerts_district_day_key"),
    )
    op.create_index("ix_gps_alerts_day", "gps_alerts", ["day"])
    with op.batch_alter_table("coverage_vehicles") as b:
        b.add_column(sa.Column("segments", sa.Text().with_variant(mysql.MEDIUMTEXT(), "mysql"), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("coverage_vehicles") as b:
        b.drop_column("segments")
    op.drop_index("ix_gps_alerts_day", table_name="gps_alerts")
    op.drop_table("gps_alerts")

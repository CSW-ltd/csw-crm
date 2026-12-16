"""Texnika: kunning aniq izi (SmartGPS xabarlari, siqilgan) — masofa va poligon reysi xaritada ko'rsatiladi.

Revision ID: 0065
Revises: 0064
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0065"
down_revision = "0064"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "vehicle_day_tracks",
        sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id", ondelete="CASCADE", name="fk_vehicle_day_tracks_vehicle"), primary_key=True),
        sa.Column("day", sa.Date, primary_key=True),
        sa.Column("n", sa.Integer, nullable=False),
        sa.Column("data", sa.LargeBinary().with_variant(mysql.MEDIUMBLOB(), "mysql"), nullable=False),
    )
    op.create_index("ix_vehicle_day_tracks_day", "vehicle_day_tracks", ["day"])


def downgrade() -> None:
    op.drop_table("vehicle_day_tracks")

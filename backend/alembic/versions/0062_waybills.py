"""W: yo'l varaqasi (Путевой лист, 4-c) — grafik saqlanganda har ishlaydigan mashina uchun; QR bilan tekshiriladi.

Revision ID: 0062
Revises: 0061
"""
import sqlalchemy as sa
from alembic import op

revision = "0062"
down_revision = "0061"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "waybills",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("district_id", sa.Integer, sa.ForeignKey("districts.id", name="fk_waybills_district"), nullable=False),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("year", sa.Integer, nullable=False),
        sa.Column("number", sa.Integer, nullable=False),
        sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id", ondelete="CASCADE", name="fk_waybills_vehicle"), nullable=False),
        sa.Column("data", sa.Text, nullable=False),
        sa.Column("data_hash", sa.String(64), nullable=False),
        sa.Column("token", sa.String(32), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="active"),
        sa.Column("created_by_id", sa.Integer, sa.ForeignKey("users.id", name="fk_waybills_created_by"), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("annulled_at", sa.DateTime, nullable=True),
        sa.UniqueConstraint("district_id", "year", "number", name="uq_waybills_number"),
        sa.UniqueConstraint("token", name="uq_waybills_token"),
    )
    op.create_index("ix_waybills_district_day", "waybills", ["district_id", "day"])


def downgrade() -> None:
    op.drop_index("ix_waybills_district_day", table_name="waybills")
    op.drop_table("waybills")

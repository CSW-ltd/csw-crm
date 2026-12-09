"""W3a Grafik: «Chiqmaydi» — mashina shu kuni ishga chiqmaydi (sabab bilan).

Revision ID: 0048
Revises: 0047
"""
from alembic import op
import sqlalchemy as sa

revision = '0048'
down_revision = '0047'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "vehicle_day_off",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("district_id", sa.Integer(), sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), sa.ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reason", sa.String(200), nullable=False),
        sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.UniqueConstraint("day", "vehicle_id", name="uq_vehicle_day_off"),
    )
    op.create_index("ix_vehicle_day_off_day", "vehicle_day_off", ["day"])
    op.create_index("ix_vehicle_day_off_district_id", "vehicle_day_off", ["district_id"])


def downgrade() -> None:
    op.drop_index("ix_vehicle_day_off_district_id", "vehicle_day_off")
    op.drop_index("ix_vehicle_day_off_day", "vehicle_day_off")
    op.drop_table("vehicle_day_off")

"""Texnikani tumanlar orasida ko'chirish: vehicle_transfers; vehicle_months — tuman bo'yicha (kesh, worker qayta yig'adi).

Revision ID: 0069
Revises: 0068
"""
import sqlalchemy as sa
from alembic import op

revision = "0069"
down_revision = "0068"
branch_labels = None
depends_on = None


def _months(with_district: bool) -> None:
    cols = [sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id", ondelete="CASCADE", name="fk_vehicle_months_vehicle"),
                      primary_key=True),
            sa.Column("month", sa.Date, primary_key=True)]
    if with_district:
        cols.append(sa.Column("district_id", sa.Integer, sa.ForeignKey("districts.id", name="fk_vehicle_months_district"), primary_key=True))
    op.create_table("vehicle_months", *cols, sa.Column("data", sa.Text, nullable=False), sa.Column("last_day", sa.Date, nullable=False),
                    sa.Column("updated_at", sa.DateTime, nullable=False))
    op.create_index("ix_vehicle_months_month", "vehicle_months", ["month"])


def upgrade() -> None:
    op.create_table(
        "vehicle_transfers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id", ondelete="CASCADE", name="fk_vehicle_transfers_vehicle"), nullable=False),
        sa.Column("from_district_id", sa.Integer, sa.ForeignKey("districts.id", name="fk_vehicle_transfers_from"), nullable=False),
        sa.Column("to_district_id", sa.Integer, sa.ForeignKey("districts.id", name="fk_vehicle_transfers_to"), nullable=False),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("origin", sa.String(10), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("actor_id", sa.Integer, sa.ForeignKey("users.id", name="fk_vehicle_transfers_actor")),
        sa.Column("at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_vehicle_transfers_vehicle_id", "vehicle_transfers", ["vehicle_id"])
    # vehicle_months — vehicle_days'dan yig'iladigan kesh: qayta yaratiladi, gps-worker ishga tushganda to'ldiradi (yearly.fill)
    op.drop_table("vehicle_months")
    _months(True)


def downgrade() -> None:
    op.drop_table("vehicle_months")
    _months(False)
    op.drop_index("ix_vehicle_transfers_vehicle_id", table_name="vehicle_transfers")
    op.drop_table("vehicle_transfers")

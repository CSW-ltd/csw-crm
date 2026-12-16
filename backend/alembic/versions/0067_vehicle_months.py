"""Mashinaning oylik jami ko'rsatkichlari — «Mening mashinalarim» yillik hisobi shundan yig'iladi.

Revision ID: 0067
Revises: 0066
"""
import sqlalchemy as sa
from alembic import op

revision = "0067"
down_revision = "0066"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "vehicle_months",
        sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id", ondelete="CASCADE", name="fk_vehicle_months_vehicle"), primary_key=True),
        sa.Column("month", sa.Date, primary_key=True),
        sa.Column("data", sa.Text, nullable=False),
        sa.Column("last_day", sa.Date, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_vehicle_months_month", "vehicle_months", ["month"])


def downgrade() -> None:
    op.drop_table("vehicle_months")

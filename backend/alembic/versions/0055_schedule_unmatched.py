"""ТЕХ СВОДКА: CRM'da topilmagan mashina qatori saqlanadi (work_schedule_unmatched); haydovchi matni va maxsus topshiriq.

Revision ID: 0055
Revises: 0054
"""
import sqlalchemy as sa
from alembic import op

revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("work_schedule") as b:
        b.add_column(sa.Column("driver_text", sa.String(150), nullable=True))
        b.add_column(sa.Column("task", sa.String(40), nullable=True))
    op.create_table(
        "work_schedule_unmatched",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("district_id", sa.Integer, sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("raw_plate", sa.String(40), nullable=False),
        sa.Column("plate_key", sa.String(40), nullable=False),
        sa.Column("driver_id", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("driver_text", sa.String(150), nullable=True),
        sa.Column("service", sa.String(12), nullable=False),
        sa.Column("mahalla_ids", sa.String(1000), nullable=True),
        sa.Column("mahallas", sa.String(500), nullable=True),
        sa.Column("task", sa.String(40), nullable=True),
        sa.Column("created_by_id", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("district_id", "day", "plate_key", name="uq_ws_unmatched"),
    )
    op.create_index("ix_work_schedule_unmatched_day", "work_schedule_unmatched", ["day"])
    op.create_index("ix_work_schedule_unmatched_district_id", "work_schedule_unmatched", ["district_id"])


def downgrade() -> None:
    op.drop_table("work_schedule_unmatched")
    with op.batch_alter_table("work_schedule") as b:
        b.drop_column("task")
        b.drop_column("driver_text")

"""G1: grafik o'zgarishlari tarixi — schedule_changes (izoh + xulosa).

Revision ID: 0050
Revises: 0049
"""
from alembic import op
import sqlalchemy as sa

revision = '0050'
down_revision = '0049'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "schedule_changes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("district_id", sa.Integer(), sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reason", sa.String(1000), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_schedule_changes_district_day", "schedule_changes", ["district_id", "day"])


def downgrade() -> None:
    op.drop_index("ix_schedule_changes_district_day", "schedule_changes")
    op.drop_table("schedule_changes")

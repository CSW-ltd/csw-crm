"""G2: grafikda «Nosoz» (davom etadigan holat), 15 kunlik qayta hisoblash navbati, eski kunni admin ochishi,
to'ldirilmagan grafik (ish kuni) haqida bir martalik ogohlantirish.

Revision ID: 0061
Revises: 0060
"""
import sqlalchemy as sa
from alembic import op

revision = "0061"
down_revision = "0060"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "vehicle_repairs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("district_id", sa.Integer, sa.ForeignKey("districts.id", name="fk_vehicle_repairs_district"), nullable=False),
        sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id", ondelete="CASCADE", name="fk_vehicle_repairs_vehicle"), nullable=False),
        sa.Column("from_day", sa.Date, nullable=False),
        sa.Column("to_day", sa.Date, nullable=True),
        sa.Column("reason", sa.String(1000), nullable=False),
        sa.Column("close_reason", sa.String(1000), nullable=True),
        sa.Column("created_by_id", sa.Integer, sa.ForeignKey("users.id", name="fk_vehicle_repairs_created_by"), nullable=True),
        sa.Column("closed_by_id", sa.Integer, sa.ForeignKey("users.id", name="fk_vehicle_repairs_closed_by"), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("closed_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_vehicle_repairs_vehicle", "vehicle_repairs", ["vehicle_id", "from_day"])
    op.create_index("ix_vehicle_repairs_district", "vehicle_repairs", ["district_id", "from_day"])
    op.create_table(
        "schedule_unlocks",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("district_id", sa.Integer, sa.ForeignKey("districts.id", name="fk_schedule_unlocks_district"), nullable=False),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("by_id", sa.Integer, sa.ForeignKey("users.id", name="fk_schedule_unlocks_by"), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("district_id", "day", name="uq_schedule_unlocks"),
    )
    op.create_table(
        "schedule_missed",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("district_id", sa.Integer, sa.ForeignKey("districts.id", name="fk_schedule_missed_district"), nullable=False),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("staff", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("district_id", "day", name="uq_schedule_missed"),
    )
    op.create_table(
        "gps_recalc_jobs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("district_id", sa.Integer, sa.ForeignKey("districts.id", name="fk_gps_recalc_jobs_district"), nullable=False),
        sa.Column("days", sa.Text, nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="queued"),
        sa.Column("requested_by_id", sa.Integer, sa.ForeignKey("users.id", name="fk_gps_recalc_jobs_by"), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("started_at", sa.DateTime, nullable=True),
        sa.Column("finished_at", sa.DateTime, nullable=True),
        sa.Column("result", sa.Text, nullable=True),
    )
    op.create_index("ix_gps_recalc_jobs_status", "gps_recalc_jobs", ["status", "id"])


def downgrade() -> None:
    op.drop_index("ix_gps_recalc_jobs_status", table_name="gps_recalc_jobs")
    op.drop_table("gps_recalc_jobs")
    op.drop_table("schedule_missed")
    op.drop_table("schedule_unlocks")
    op.drop_index("ix_vehicle_repairs_district", table_name="vehicle_repairs")
    op.drop_index("ix_vehicle_repairs_vehicle", table_name="vehicle_repairs")
    op.drop_table("vehicle_repairs")

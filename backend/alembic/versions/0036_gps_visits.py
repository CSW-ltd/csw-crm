"""GPS H3: МСП/konteyner tashriflari agentdagidek — SmartGPS tashrif shablonidan barcha tashriflar (gps_visits) va kun holati
(gps_visit_days). Eski object_visits (CRM o'zi hisoblagan eng yaxshi tashrif) olib tashlanadi.

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-04 12:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0036'
down_revision = '0035'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "gps_visits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("district_id", sa.Integer(), sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("zone_name", sa.String(200), nullable=False),
        sa.Column("object_id", sa.Integer(), sa.ForeignKey("gps_objects.id", ondelete="SET NULL"), nullable=True),
        sa.Column("unit_name", sa.String(150), nullable=False, server_default=""),
        sa.Column("vehicle_id", sa.Integer(), sa.ForeignKey("vehicles.id", ondelete="SET NULL"), nullable=True),
        sa.Column("entered_at", sa.DateTime(), nullable=True),
        sa.Column("exited_at", sa.DateTime(), nullable=True),
        sa.Column("dur_s", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_gps_visits_district_day", "gps_visits", ["district_id", "day"])
    op.create_table(
        "gps_visit_days",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("district_id", sa.Integer(), sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("final", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("visits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.String(300), nullable=True),
        sa.Column("computed_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("district_id", "day", name="uq_gps_visit_days_district_day"),
    )
    op.drop_table("object_visits")  # indekslari jadval bilan birga (MySQL FK indeksini alohida o'chirishga yo'l qo'ymaydi)


def downgrade() -> None:
    op.create_table(
        "object_visits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("district_id", sa.Integer(), sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("object_id", sa.Integer(), sa.ForeignKey("gps_objects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), sa.ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("entered_at", sa.DateTime(), nullable=False),
        sa.Column("stay_s", sa.Integer(), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("computed_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("day", "object_id", name="uq_object_visits_day_object"),
    )
    op.create_index("ix_object_visits_district_id", "object_visits", ["district_id"])
    op.create_index("ix_object_visits_object_id", "object_visits", ["object_id"])
    op.drop_table("gps_visit_days")
    op.drop_table("gps_visits")  # indeksi jadval bilan birga (district_id FK uni ishlatadi)

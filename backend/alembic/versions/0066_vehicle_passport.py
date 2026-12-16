"""Firmalar (balansida turgan MChJ), texnika pasporti, hujjat / rasm fayllari va o'zgarishlar tarixi.

Revision ID: 0066
Revises: 0065
"""
import sqlalchemy as sa
from alembic import op

revision = "0066"
down_revision = "0065"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "vehicle_firms",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("stir", sa.String(9), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("stir", name="uq_vehicle_firms_stir"),
    )
    with op.batch_alter_table("vehicles") as b:
        b.add_column(sa.Column("firm_id", sa.Integer, nullable=True))
        b.create_foreign_key("fk_vehicles_firm", "vehicle_firms", ["firm_id"], ["id"])
    op.create_table(
        "vehicle_passports",
        sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id", ondelete="CASCADE", name="fk_vehicle_passports_vehicle"), primary_key=True),
        sa.Column("kind", sa.String(80), nullable=True),
        sa.Column("fuel", sa.String(10), nullable=True),
        sa.Column("year", sa.Integer, nullable=True),
        sa.Column("engine_no", sa.String(40), nullable=True),
        sa.Column("chassis_no", sa.String(40), nullable=True),
        sa.Column("tech_no", sa.String(20), nullable=True),
        sa.Column("camera", sa.Boolean, nullable=True),
        sa.Column("price", sa.Numeric(15, 2), nullable=True),
        sa.Column("price_on", sa.Date, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("chassis_no", name="uq_vehicle_passports_chassis"),
        sa.UniqueConstraint("tech_no", name="uq_vehicle_passports_tech"),
    )
    op.create_table(
        "vehicle_files",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id", ondelete="CASCADE", name="fk_vehicle_files_vehicle"), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("file_key", sa.String(200), nullable=False),
        sa.Column("ctype", sa.String(30), nullable=False),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("size", sa.Integer, nullable=False),
        sa.Column("uploaded_by_id", sa.Integer, sa.ForeignKey("users.id", name="fk_vehicle_files_uploaded_by"), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("replaced_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_vehicle_files_vehicle", "vehicle_files", ["vehicle_id"])
    op.create_table(
        "vehicle_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id", ondelete="CASCADE", name="fk_vehicle_events_vehicle"), nullable=False),
        sa.Column("at", sa.DateTime, nullable=False),
        sa.Column("actor_id", sa.Integer, sa.ForeignKey("users.id", name="fk_vehicle_events_actor"), nullable=True),
        sa.Column("action", sa.String(10), nullable=False),
        sa.Column("summary", sa.Text, nullable=False),
    )
    op.create_index("ix_vehicle_events_vehicle", "vehicle_events", ["vehicle_id"])


def downgrade() -> None:
    for t in ("vehicle_events", "vehicle_files", "vehicle_passports"):
        op.drop_table(t)
    with op.batch_alter_table("vehicles") as b:
        b.drop_constraint("fk_vehicles_firm", type_="foreignkey")
        b.drop_column("firm_id")
    op.drop_table("vehicle_firms")

"""Hashar — bir kunlik yordam (2026-12-19): boshqa tuman texnikasi bir kunga qabul qiluvchi tuman grafigiga; work_schedule.hashar_id.

Revision ID: 0070
Revises: 0069
"""
import sqlalchemy as sa
from alembic import op

revision = "0070"
down_revision = "0069"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "hashar",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id", ondelete="CASCADE", name="fk_hashar_vehicle"), nullable=False),
        sa.Column("from_district_id", sa.Integer, sa.ForeignKey("districts.id", name="fk_hashar_from"), nullable=False),
        sa.Column("to_district_id", sa.Integer, sa.ForeignKey("districts.id", name="fk_hashar_to"), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("service", sa.String(12), nullable=False, server_default="individual"),
        sa.Column("mahalla_ids", sa.Text, nullable=False),  # MySQL: TEXT ustunda DEFAULT yo'q (1101) — sukut modelda
        sa.Column("object_ids", sa.Text, nullable=False),  # MySQL: TEXT ustunda DEFAULT yo'q (1101) — sukut modelda
        sa.Column("note", sa.String(500)),
        sa.Column("requested_by_id", sa.Integer, sa.ForeignKey("users.id", name="fk_hashar_req"), nullable=False),
        sa.Column("decided_by_id", sa.Integer, sa.ForeignKey("users.id", name="fk_hashar_dec")),
        sa.Column("decided_at", sa.DateTime),
        sa.Column("decision_note", sa.String(1000)),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_hashar_day", "hashar", ["day"])
    op.create_index("ix_hashar_vehicle_id", "hashar", ["vehicle_id"])
    with op.batch_alter_table("work_schedule") as b:
        b.add_column(sa.Column("hashar_id", sa.Integer, sa.ForeignKey("hashar.id", ondelete="SET NULL", name="fk_work_schedule_hashar")))


def downgrade() -> None:
    with op.batch_alter_table("work_schedule") as b:
        b.drop_constraint("fk_work_schedule_hashar", type_="foreignkey")
        b.drop_column("hashar_id")
    op.drop_index("ix_hashar_vehicle_id", table_name="hashar")
    op.drop_index("ix_hashar_day", table_name="hashar")
    op.drop_table("hashar")

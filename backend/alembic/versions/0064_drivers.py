"""Haydovchilar kartasi: F.I.Sh. bo'laklari, guvohnoma, doimiy texnika (1:1), mahallalar, PDF hujjatlar va o'zgarishlar tarixi.

Revision ID: 0064
Revises: 0063
"""
import sqlalchemy as sa
from alembic import op

revision = "0064"
down_revision = "0063"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "driver_profiles",
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_driver_profiles_user"), primary_key=True),
        sa.Column("last_name", sa.String(60), nullable=False),
        sa.Column("first_name", sa.String(60), nullable=False),
        sa.Column("middle_name", sa.String(60), nullable=False),
        sa.Column("license_no", sa.String(20), nullable=False),
        sa.Column("license_categories", sa.String(40), nullable=False),
        sa.Column("license_issued_on", sa.Date, nullable=False),
        sa.Column("license_expires_on", sa.Date, nullable=False),
        sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id", ondelete="SET NULL", name="fk_driver_profiles_vehicle"), nullable=True),
        sa.Column("archived_at", sa.DateTime, nullable=True),
        sa.Column("archive_reason", sa.String(300), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("license_no", name="uq_driver_profiles_license"),
        sa.UniqueConstraint("vehicle_id", name="uq_driver_profiles_vehicle"),
    )
    op.create_table(
        "driver_mahallas",
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_driver_mahallas_user"), primary_key=True),
        sa.Column("mahalla_id", sa.Integer, sa.ForeignKey("mahallas.id", ondelete="CASCADE", name="fk_driver_mahallas_mahalla"), primary_key=True),
    )
    op.create_table(
        "driver_files",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_driver_files_user"), nullable=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id", ondelete="SET NULL", name="fk_driver_files_vehicle"), nullable=True),
        sa.Column("file_key", sa.String(200), nullable=False),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("size", sa.Integer, nullable=False),
        sa.Column("uploaded_by_id", sa.Integer, sa.ForeignKey("users.id", name="fk_driver_files_uploaded_by"), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("replaced_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_driver_files_user", "driver_files", ["user_id"])
    op.create_table(
        "driver_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_driver_events_user"), nullable=False),
        sa.Column("at", sa.DateTime, nullable=False),
        sa.Column("actor_id", sa.Integer, sa.ForeignKey("users.id", name="fk_driver_events_actor"), nullable=True),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("summary", sa.Text, nullable=False),
    )
    op.create_index("ix_driver_events_user", "driver_events", ["user_id"])


def downgrade() -> None:
    for t in ("driver_events", "driver_files", "driver_mahallas", "driver_profiles"):
        op.drop_table(t)

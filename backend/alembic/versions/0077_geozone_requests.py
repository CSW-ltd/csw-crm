"""Geozona tahriri va tasdig'i (G1b-3, 2026-12-23): geozone_requests — yaratish / o'zgartirish / o'chirish so'rovlari va tarixi
(eski, so'ralgan va yakuniy shakl); geozone_grants — mahalla uchun «Bir marta» ruxsati; geozones.crm_state — CRM'da o'zgartirilgan
geozonani SmartGPS sinxroni qaytarib yubormaydi, ext_hash — SmartGPS'dagi oxirgi holati.

Revision ID: 0077
Revises: 0076
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import MEDIUMTEXT

revision = "0077"
down_revision = "0076"
branch_labels = None
depends_on = None

BIG = sa.Text().with_variant(MEDIUMTEXT(), "mysql")


def upgrade() -> None:
    op.add_column("geozones", sa.Column("crm_state", sa.String(10), nullable=True))
    op.add_column("geozones", sa.Column("ext_hash", sa.String(64), nullable=True))
    op.create_table(
        "geozone_requests",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("state", sa.String(10), nullable=False),
        sa.Column("via", sa.String(10), nullable=False),
        sa.Column("open_key", sa.String(40), nullable=True),
        sa.Column("district_id", sa.Integer, sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("geozone_id", sa.Integer, sa.ForeignKey("geozones.id", ondelete="SET NULL"), nullable=True),
        sa.Column("folder_id", sa.Integer, sa.ForeignKey("geozone_folders.id", ondelete="SET NULL"), nullable=True),
        sa.Column("name", sa.String(200), nullable=True),
        sa.Column("old_shape", BIG, nullable=True),
        sa.Column("new_shape", BIG, nullable=True),
        sa.Column("final_shape", BIG, nullable=True),
        sa.Column("base_hash", sa.String(64), nullable=True),
        sa.Column("note", sa.String(500), nullable=True),
        sa.Column("created_by_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("decided_by_id", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("decided_at", sa.DateTime, nullable=True),
        sa.Column("decision_note", sa.String(500), nullable=True),
        sa.UniqueConstraint("open_key", name="uq_geozone_requests_open_key"),
    )
    op.create_index("ix_geozone_requests_state", "geozone_requests", ["state"])
    op.create_index("ix_geozone_requests_district_id", "geozone_requests", ["district_id"])
    op.create_index("ix_geozone_requests_geozone_id", "geozone_requests", ["geozone_id"])
    op.create_table(
        "geozone_grants",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("folder_id", sa.Integer, sa.ForeignKey("geozone_folders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("granted_by_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("granted_at", sa.DateTime, nullable=False),
        sa.Column("used_by_id", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("used_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_geozone_grants_folder_id", "geozone_grants", ["folder_id"])


def downgrade() -> None:
    op.drop_table("geozone_grants")
    op.drop_table("geozone_requests")
    with op.batch_alter_table("geozones") as b:
        b.drop_column("ext_hash")
        b.drop_column("crm_state")

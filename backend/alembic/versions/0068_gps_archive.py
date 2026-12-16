"""GPS arxivi: S3'dagi xom xabarlar ro'yxati, kunlik ma'lumotnoma nusxalari va geozona versiyalari.

Revision ID: 0068
Revises: 0067
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0068"
down_revision = "0067"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "gps_archive_days",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("source_id", sa.Integer, sa.ForeignKey("gps_sources.id", name="fk_gps_archive_days_source"), nullable=False),
        sa.Column("ext_unit_id", sa.Integer, nullable=False),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("district_id", sa.Integer, sa.ForeignKey("districts.id", name="fk_gps_archive_days_district"), nullable=False),
        sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id", ondelete="SET NULL", name="fk_gps_archive_days_vehicle")),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("messages", sa.Integer, nullable=False, server_default="0"),
        sa.Column("bytes", sa.Integer, nullable=False, server_default="0"),
        sa.Column("sha256", sa.String(64)),
        sa.Column("has_report", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("settled", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("tries", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error", sa.String(300)),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("source_id", "ext_unit_id", "day", name="uq_gps_archive_days_unit_day"),
    )
    op.create_index("ix_gps_archive_days_district_day", "gps_archive_days", ["district_id", "day"])
    op.create_table(
        "gps_archive_refs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("source_id", sa.Integer, sa.ForeignKey("gps_sources.id", name="fk_gps_archive_refs_source"), nullable=False),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("key", sa.String(200), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("bytes", sa.Integer, nullable=False),
        sa.Column("stats", sa.Text),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_gps_archive_refs_source_id", "gps_archive_refs", ["source_id"])
    op.create_table(
        "geozone_versions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("geozone_id", sa.Integer, sa.ForeignKey("geozones.id", ondelete="CASCADE", name="fk_geozone_versions_geozone"), nullable=False),
        sa.Column("valid_from", sa.DateTime, nullable=False),
        sa.Column("valid_to", sa.DateTime),
        sa.Column("reason", sa.String(10), nullable=False),
        sa.Column("hash", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("name", sa.String(200)),
        sa.Column("width_m", sa.Float),
        sa.Column("radius_m", sa.Float),
        sa.Column("coords", sa.Text().with_variant(mysql.MEDIUMTEXT(), "mysql"), nullable=False),
    )
    op.create_index("ix_geozone_versions_geozone_id", "geozone_versions", ["geozone_id"])
    op.create_index("ix_geozone_versions_valid_from", "geozone_versions", ["valid_from"])


def downgrade() -> None:
    op.drop_table("geozone_versions")
    op.drop_table("gps_archive_refs")
    op.drop_table("gps_archive_days")

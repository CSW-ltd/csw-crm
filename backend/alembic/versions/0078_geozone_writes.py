"""Geozonalarni SmartGPS'ga yozish (G1b-4, 2026-12-23): geozone_writes — har geozonaga bitta navbat qatori (create / update / delete;
pending / ok / error / drift), geozones.crm_type — CRM'da yaratilgan geozona turi (SmartGPS guruhini tanlash uchun).
G1b-3 da CRM'da o'zgarib, hali yozilmagan geozonalar navbatga qo'yiladi.

Revision ID: 0078
Revises: 0077
"""
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import MEDIUMTEXT

revision = "0078"
down_revision = "0077"
branch_labels = None
depends_on = None

BIG = sa.Text().with_variant(MEDIUMTEXT(), "mysql")


def upgrade() -> None:
    op.add_column("geozones", sa.Column("crm_type", sa.String(10), nullable=True))
    op.create_table(
        "geozone_writes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("geozone_id", sa.Integer, sa.ForeignKey("geozones.id", ondelete="CASCADE"), nullable=False),
        sa.Column("op", sa.String(10), nullable=False),
        sa.Column("state", sa.String(10), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("next_try_at", sa.DateTime, nullable=True),
        sa.Column("last_error", sa.String(500), nullable=True),
        sa.Column("target_res", sa.Integer, nullable=True),
        sa.Column("target_groups", sa.String(500), nullable=True),
        sa.Column("group_pending", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("remote_shape", BIG, nullable=True),
        sa.Column("requested_by_id", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("requested_at", sa.DateTime, nullable=False),
        sa.Column("written_at", sa.DateTime, nullable=True),
        sa.UniqueConstraint("geozone_id", name="uq_geozone_writes_geozone_id"),
    )
    op.create_index("ix_geozone_writes_state", "geozone_writes", ["state"])
    op.execute("UPDATE geozones SET crm_type = 'stick' WHERE crm_state = 'new' AND id IN (SELECT geozone_id FROM mahalla_geozones WHERE role = 'stick')")
    # respublika / viloyat / tuman chegaralari — faqat CRM'da, navbatga qo'yilmaydi
    op.execute("UPDATE geozones SET crm_type = 'area' WHERE id IN (SELECT geozone_id FROM geozone_folders WHERE level <> 'group' AND geozone_id IS NOT NULL)")
    op.execute(sa.text(
        "INSERT INTO geozone_writes (geozone_id, op, state, attempts, group_pending, requested_at) "
        "SELECT id, CASE crm_state WHEN 'new' THEN 'create' WHEN 'deleted' THEN 'delete' ELSE 'update' END, 'pending', 0, 0, :now FROM geozones "
        "WHERE (crm_state IN ('new', 'edited') OR (crm_state = 'deleted' AND ext_resource_id <> 0)) AND (crm_type IS NULL OR crm_type <> 'area')"
    ).bindparams(sa.bindparam("now", datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0), sa.DateTime)))


def downgrade() -> None:
    op.drop_table("geozone_writes")
    with op.batch_alter_table("geozones") as b:
        b.drop_column("crm_type")

"""Geozona tugunlari (G1b-1, 2026-12-22): papkaning o'z chizmasi (geozone_folders.geozone_id — respublika / viloyat / tuman
chegarasi, «papkaga aylantirilgan» geozona), mahalla avto papkasi (mahalla_id: chegara — chizma, tayoqchalar — avto tarkib) va
geozone_folder_items.auto (sinxron qo'ygan, qo'lda olinmaydigan a'zolik).

Revision ID: 0075
Revises: 0074
"""
import sqlalchemy as sa
from alembic import op

revision = "0075"
down_revision = "0074"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("geozone_folders") as b:
        b.add_column(sa.Column("geozone_id", sa.Integer, nullable=True))
        b.add_column(sa.Column("mahalla_id", sa.Integer, nullable=True))
        b.create_foreign_key("fk_geozone_folders_geozone_id_geozones", "geozones", ["geozone_id"], ["id"], ondelete="SET NULL")
        b.create_foreign_key("fk_geozone_folders_mahalla_id_mahallas", "mahallas", ["mahalla_id"], ["id"], ondelete="SET NULL")
        b.create_unique_constraint("uq_geozone_folders_geozone_id", ["geozone_id"])
        b.create_unique_constraint("uq_geozone_folders_mahalla_id", ["mahalla_id"])
    with op.batch_alter_table("geozone_folder_items") as b:
        b.add_column(sa.Column("auto", sa.Boolean, nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("geozone_folder_items") as b:
        b.drop_column("auto")
    with op.batch_alter_table("geozone_folders") as b:
        b.drop_constraint("uq_geozone_folders_mahalla_id", type_="unique")
        b.drop_constraint("uq_geozone_folders_geozone_id", type_="unique")
        b.drop_constraint("fk_geozone_folders_mahalla_id_mahallas", type_="foreignkey")
        b.drop_constraint("fk_geozone_folders_geozone_id_geozones", type_="foreignkey")
        b.drop_column("mahalla_id")
        b.drop_column("geozone_id")

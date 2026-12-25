"""Bozor shartnomasi (T1c, 2026-12-25): sites — bozor boshqaruvi korxonasi (customer_id: shartnomasi bor), holati (pending: GPS hali
tasdiqlamagan, joylashuvi bo'sh bo'lishi mumkin) va kim / qachon tasdiqlagani; mavjud nuqtalar — tasdiqlangan.
vehicle_idle.manual_by_id — to'xtagan sanani kim kiritgan (rahbar kiritganini dispetcher o'zgartirmaydi).

Revision ID: 0082
Revises: 0081
"""
import sqlalchemy as sa
from alembic import op

revision = "0082"
down_revision = "0081"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sites") as b:
        b.add_column(sa.Column("customer_id", sa.Integer, nullable=True))
        b.add_column(sa.Column("status", sa.String(10), nullable=False, server_default="confirmed"))
        b.add_column(sa.Column("confirmed_by_id", sa.Integer, nullable=True))
        b.add_column(sa.Column("confirmed_at", sa.DateTime, nullable=True))
        b.alter_column("lat", existing_type=sa.Float, nullable=True)
        b.alter_column("lng", existing_type=sa.Float, nullable=True)
        b.alter_column("geofence", existing_type=sa.Text, nullable=True)
        b.create_unique_constraint("uq_sites_customer", ["customer_id"])
        b.create_foreign_key("fk_sites_customer", "customers", ["customer_id"], ["id"])
        b.create_foreign_key("fk_sites_confirmed_by", "users", ["confirmed_by_id"], ["id"])
    op.execute("UPDATE sites SET confirmed_by_id = created_by_id, confirmed_at = created_at")
    with op.batch_alter_table("vehicle_idle") as b:
        b.add_column(sa.Column("manual_by_id", sa.Integer, nullable=True))
        b.create_foreign_key("fk_vehicle_idle_manual_by", "users", ["manual_by_id"], ["id"])


def downgrade() -> None:
    with op.batch_alter_table("vehicle_idle") as b:
        b.drop_constraint("fk_vehicle_idle_manual_by", type_="foreignkey")
        b.drop_column("manual_by_id")
    op.execute("UPDATE customers SET site_id = NULL WHERE site_id IN (SELECT id FROM sites WHERE status = 'pending')")
    op.execute("DELETE FROM sites WHERE status = 'pending'")
    with op.batch_alter_table("sites") as b:
        b.drop_constraint("fk_sites_confirmed_by", type_="foreignkey")
        b.drop_constraint("fk_sites_customer", type_="foreignkey")
        b.drop_constraint("uq_sites_customer", type_="unique")
        b.alter_column("geofence", existing_type=sa.Text, nullable=False)
        b.alter_column("lng", existing_type=sa.Float, nullable=False)
        b.alter_column("lat", existing_type=sa.Float, nullable=False)
        for c in ("confirmed_at", "confirmed_by_id", "status", "customer_id"):
            b.drop_column(c)

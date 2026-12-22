"""SmartGPS'dagi mavjud geozonani shartnomaga bog'lash (2026-12-22): customer_zones.linked; customers.geofence — MySQL'da MEDIUMTEXT
(SmartGPS poligonlari 200 nuqtadan katta bo'lishi mumkin).

Revision ID: 0072
Revises: 0071
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import MEDIUMTEXT

revision = "0072"
down_revision = "0071"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("customer_zones") as b:
        b.add_column(sa.Column("linked", sa.Boolean, nullable=False, server_default=sa.false()))
    if op.get_bind().dialect.name == "mysql":
        op.alter_column("customers", "geofence", existing_type=sa.Text, type_=MEDIUMTEXT, existing_nullable=True)


def downgrade() -> None:
    if op.get_bind().dialect.name == "mysql":
        op.alter_column("customers", "geofence", existing_type=MEDIUMTEXT, type_=sa.Text, existing_nullable=True)
    with op.batch_alter_table("customer_zones") as b:
        b.drop_column("linked")

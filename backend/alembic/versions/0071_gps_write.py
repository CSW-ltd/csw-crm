"""Joylashuv → SmartGPS (2026-12-21): GPS ulanishiga alohida yozish tokeni va resurs; shartnoma geozonalari navbati customer_zones.

Revision ID: 0071
Revises: 0070
"""
import sqlalchemy as sa
from alembic import op

revision = "0071"
down_revision = "0070"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("gps_sources") as b:
        b.add_column(sa.Column("write_token_enc", sa.Text))
        b.add_column(sa.Column("write_token_status", sa.String(10), nullable=False, server_default="none"))
        b.add_column(sa.Column("write_token_user", sa.String(100)))
        b.add_column(sa.Column("write_token_set_at", sa.DateTime))
        b.add_column(sa.Column("write_resource_id", sa.Integer))
        b.add_column(sa.Column("write_resource_name", sa.String(150)))
    op.create_table(
        "customer_zones",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("customer_id", sa.Integer, sa.ForeignKey("customers.id", ondelete="CASCADE", name="fk_customer_zones_customer"),
                  nullable=False),
        sa.Column("district_id", sa.Integer, sa.ForeignKey("districts.id", name="fk_customer_zones_district"), nullable=False),
        sa.Column("source_id", sa.Integer, sa.ForeignKey("gps_sources.id", name="fk_customer_zones_source")),
        sa.Column("ext_resource_id", sa.Integer),
        sa.Column("ext_zone_id", sa.Integer),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("payload", sa.Text, nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("remote_hash", sa.String(64)),
        sa.Column("state", sa.String(10), nullable=False, server_default="pending"),
        sa.Column("op", sa.String(10), nullable=False, server_default="create"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("next_try_at", sa.DateTime),
        sa.Column("last_error", sa.String(500)),
        sa.Column("requested_by_id", sa.Integer, sa.ForeignKey("users.id", name="fk_customer_zones_user")),
        sa.Column("requested_at", sa.DateTime),
        sa.Column("written_at", sa.DateTime),
        sa.Column("checked_at", sa.DateTime),
        sa.Column("delete_note", sa.String(500)),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("customer_id", name="uq_customer_zones_customer"),
    )
    op.create_index("ix_customer_zones_district_id", "customer_zones", ["district_id"])
    op.create_index("ix_customer_zones_state", "customer_zones", ["state"])


def downgrade() -> None:
    op.drop_index("ix_customer_zones_state", table_name="customer_zones")
    op.drop_index("ix_customer_zones_district_id", table_name="customer_zones")
    op.drop_table("customer_zones")
    with op.batch_alter_table("gps_sources") as b:
        for c in ("write_resource_name", "write_resource_id", "write_token_set_at", "write_token_user", "write_token_status", "write_token_enc"):
            b.drop_column(c)

"""S1c: korxonalar reestri — registry_batches (yuklashlar tarixi) va registry_entities (tuman bo'yicha subyektlar, STIR).

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-04 10:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0035'
down_revision = '0034'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "registry_batches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("district_id", sa.Integer(), sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("sheet", sa.String(100), nullable=False),
        sa.Column("mode", sa.String(10), nullable=False),
        *[sa.Column(c, sa.Integer(), nullable=False, server_default="0")
          for c in ("rows", "added", "updated", "liquidated", "errors", "duplicates", "removed")],
        sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_registry_batches_district_id", "registry_batches", ["district_id"])
    op.create_table(
        "registry_entities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("district_id", sa.Integer(), sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("stir", sa.String(9), nullable=False),
        sa.Column("name", sa.String(500), nullable=False),
        sa.Column("oked", sa.String(5), nullable=True),
        sa.Column("sector", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(10), nullable=False, server_default="active"),
        sa.Column("okpo", sa.String(10), nullable=True),
        sa.Column("opf", sa.String(10), nullable=True),
        sa.Column("soato", sa.String(12), nullable=True),
        sa.Column("address", sa.String(500), nullable=True),
        sa.Column("phone", sa.String(100), nullable=True),
        sa.Column("email", sa.String(150), nullable=True),
        sa.Column("director", sa.String(200), nullable=True),
        sa.Column("employees", sa.Integer(), nullable=True),
        sa.Column("reg_date", sa.Date(), nullable=True),
        sa.Column("idle_date", sa.Date(), nullable=True),
        sa.Column("extra", sa.Text(), nullable=True),
        sa.Column("batch_id", sa.Integer(), sa.ForeignKey("registry_batches.id"), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("district_id", "stir", name="uq_registry_district_stir"),
    )
    op.create_index("ix_registry_entities_stir", "registry_entities", ["stir"])
    op.create_index("ix_registry_entities_oked", "registry_entities", ["oked"])


def downgrade() -> None:
    op.drop_index("ix_registry_entities_oked", table_name="registry_entities")
    op.drop_index("ix_registry_entities_stir", table_name="registry_entities")
    op.drop_table("registry_entities")
    op.drop_index("ix_registry_batches_district_id", table_name="registry_batches")
    op.drop_table("registry_batches")

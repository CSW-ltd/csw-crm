"""R2b: rol rahbari yopgan funksiyalar — role_closures.

Revision ID: 0052
Revises: 0051
"""
from alembic import op
import sqlalchemy as sa

revision = '0052'
down_revision = '0051'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "role_closures",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("fn", sa.String(40), nullable=False),
        sa.Column("district_id", sa.Integer(), sa.ForeignKey("districts.id"), nullable=True),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("closed_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("closed_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_role_closures_role_fn", "role_closures", ["role", "fn"])


def downgrade() -> None:
    op.drop_index("ix_role_closures_role_fn", "role_closures")
    op.drop_table("role_closures")

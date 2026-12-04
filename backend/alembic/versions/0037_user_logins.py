"""Statistika S4 «Ishchilar»: xodimning tizimdagi kunlari (user_logins) — login, 2FA va sessiya yangilanishida belgilanadi.

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-04 18:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0037'
down_revision = '0036'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_logins",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("first_at", sa.DateTime(), nullable=False),
        sa.Column("last_at", sa.DateTime(), nullable=False),
        sa.Column("logins", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_user_logins_day", "user_logins", ["day"])


def downgrade() -> None:
    op.drop_table("user_logins")  # MySQL: FK ishlatayotgan indeksni alohida o'chirib bo'lmaydi — jadval bilan birga ketadi

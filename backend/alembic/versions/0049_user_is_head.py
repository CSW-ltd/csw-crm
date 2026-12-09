"""R1: rol rahbari — users.is_head (o'sha rol + rahbar darajasi: doira respublika, 2FA majburiy).

Revision ID: 0049
Revises: 0048
"""
from alembic import op
import sqlalchemy as sa

revision = '0049'
down_revision = '0048'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("is_head", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.drop_column("is_head")

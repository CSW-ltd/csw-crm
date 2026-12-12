"""app_settings.value — Text: GPS qamrov sozlamalari JSON'i 255 belgidan uzun bo'lsa MySQL «Data too long» (500) berardi.

Revision ID: 0057
Revises: 0056
"""
import sqlalchemy as sa
from alembic import op

revision = "0057"
down_revision = "0056"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("app_settings") as b:
        b.alter_column("value", existing_type=sa.String(255), type_=sa.Text(), existing_nullable=False)


def downgrade() -> None:
    with op.batch_alter_table("app_settings") as b:
        b.alter_column("value", existing_type=sa.Text(), type_=sa.String(255), existing_nullable=False)

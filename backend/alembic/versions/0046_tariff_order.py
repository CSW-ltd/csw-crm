"""Ta'rif buyruq asosida: tariffs.order_no, order_date (yangi ta'rifda majburiy; eskilarida bo'sh).

Revision ID: 0046
Revises: 0045
"""
from alembic import op
import sqlalchemy as sa

revision = '0046'
down_revision = '0045'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("tariffs") as b:
        b.add_column(sa.Column("order_no", sa.String(50), nullable=True))
        b.add_column(sa.Column("order_date", sa.Date(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tariffs") as b:
        b.drop_column("order_date")
        b.drop_column("order_no")

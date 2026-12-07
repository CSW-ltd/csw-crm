"""B2: elektron shartnoma jarayoni — buxgalter oldindan tekshiruvi, Didox'ga yuborish (holat avtomatik o'qiladi), qog'oz imzo sababi;
ijrochilarning Didox akkauntlari (parol shifrlangan). Mavjud shartnomalar holati o'zgarmaydi.

Revision ID: 0039
Revises: 0038
"""
from alembic import op
import sqlalchemy as sa

revision = '0039'
down_revision = '0038'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "didox_accounts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider_id", sa.Integer(), sa.ForeignKey("providers.id"), nullable=False, unique=True),
        sa.Column("inn", sa.String(14), nullable=False),
        sa.Column("password_enc", sa.Text()),
        sa.Column("status", sa.String(10), nullable=False, server_default="pending"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("checked_at", sa.DateTime()),
        sa.Column("last_ok_at", sa.DateTime()),
        sa.Column("last_error", sa.String(500)),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    with op.batch_alter_table("contracts") as b:
        b.add_column(sa.Column("reviewed_at", sa.DateTime()))
        b.add_column(sa.Column("reviewed_by_id", sa.Integer()))
        b.add_column(sa.Column("sent_at", sa.DateTime()))
        b.add_column(sa.Column("didox_state", sa.String(12)))
        b.add_column(sa.Column("didox_raw", sa.Integer()))
        b.add_column(sa.Column("didox_checked_at", sa.DateTime()))
        b.add_column(sa.Column("paper_reason", sa.String(20)))
        b.add_column(sa.Column("paper_note", sa.String(500)))
        b.create_foreign_key("fk_contracts_reviewed_by", "users", ["reviewed_by_id"], ["id"])


def downgrade() -> None:
    with op.batch_alter_table("contracts") as b:
        b.drop_constraint("fk_contracts_reviewed_by", type_="foreignkey")
        for c in ("paper_note", "paper_reason", "didox_checked_at", "didox_raw", "didox_state", "sent_at", "reviewed_by_id", "reviewed_at"):
            b.drop_column(c)
    op.drop_table("didox_accounts")

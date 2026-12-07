"""B1: shartnoma shablonlari bazada, versiyalar bilan. 1-versiya — app/services/contract_templates.py (o'zgartirilmaydi):
standart (Didox) va kodda alohida shabloni bor viloyatlar (ommaviy). Mavjud imzolangan / tasdiqlangan / arxivdagi shartnomalar
o'z viloyati 1-versiyasiga bog'lanadi — hujjat aynan avvalgidek chiqadi. Loyihalar bog'lanmaydi (faol versiya bilan chiqadi).

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-07 12:00:00
"""
import json
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import MEDIUMTEXT


revision = '0038'
down_revision = '0037'
branch_labels = None
depends_on = None


def upgrade() -> None:
    from app.services import contract_templates as legacy

    op.create_table(
        "contract_templates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider_id", sa.Integer(), sa.ForeignKey("providers.id"), nullable=True),
        sa.Column("kind", sa.String(12), nullable=False, server_default="main"),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "contract_template_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("template_id", sa.Integer(), sa.ForeignKey("contract_templates.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("blocks", sa.Text().with_variant(MEDIUMTEXT(), "mysql"), nullable=False),
        sa.Column("note", sa.String(300), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("template_id", "version", name="uq_ctv_template_version"),
    )
    op.create_index("ix_contract_template_versions_template_id", "contract_template_versions", ["template_id"])
    with op.batch_alter_table("contracts") as b:
        b.add_column(sa.Column("template_version_id", sa.Integer(), nullable=True))
        b.create_foreign_key("fk_contracts_template_version", "contract_template_versions", ["template_version_id"], ["id"])

    bind = op.get_bind()
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    def add(provider_id, name, build) -> int:
        tid = bind.execute(sa.text("INSERT INTO contract_templates (provider_id, kind, name, created_at) "
                                   "VALUES (:p, 'main', :n, :t)"), {"p": provider_id, "n": name, "t": now}).lastrowid
        return bind.execute(sa.text("INSERT INTO contract_template_versions (template_id, version, blocks, note, is_active, created_at) "
                                    "VALUES (:tid, 1, :b, :note, :a, :t)"),
                            {"tid": tid, "b": json.dumps(legacy.placeholder_blocks(build), ensure_ascii=False),
                             "note": "1-versiya — avvalgi shablon", "a": True, "t": now}).lastrowid

    default_v = add(None, "Standart shartnoma", legacy.DEFAULT[1])
    by_provider: dict[int, int] = {}
    for pid, code in bind.execute(sa.text("SELECT id, code FROM providers")).all():
        key, build = legacy.BY_PROVIDER.get(code or "", legacy.DEFAULT)
        if build is not legacy.DEFAULT[1]:
            by_provider[pid] = add(pid, "Ommaviy shartnoma" if key == "ommaviy" else f"Shartnoma ({code})", build)
    rows = bind.execute(sa.text(
        "SELECT c.id, p.id FROM contracts c JOIN customers u ON u.id = c.customer_id JOIN districts d ON d.id = u.district_id "
        "LEFT JOIN providers p ON p.region_id = d.region_id WHERE c.status NOT IN ('draft', 'returned')")).all()
    for cid, pid in rows:
        bind.execute(sa.text("UPDATE contracts SET template_version_id = :v WHERE id = :c"), {"v": by_provider.get(pid, default_v), "c": cid})


def downgrade() -> None:
    with op.batch_alter_table("contracts") as b:
        b.drop_constraint("fk_contracts_template_version", type_="foreignkey")
        b.drop_column("template_version_id")
    op.drop_table("contract_template_versions")  # MySQL: FK indekslari jadval bilan birga
    op.drop_table("contract_templates")

"""D2b: o'zini o'zi band qilganlar — customers.kind (legal | self_employed) va pinfl (JSHSHIR, 14 raqam, takrorlanmaydi).
«Standart» (respublika) shablonining yangi faol versiyasi: buyurtmachi rekvizitlarida STIR → «STIR / JSHSHIR» (`{customer_id_label}`),
narx bandidan keyin `{payment_clause}` (faqat o'zini o'zi band qilganda — karta orqali to'lov). Eski versiyalar va ularga qulflangan
shartnomalar o'zgarmaydi; shablonda o'zgartirish kerak bo'lmasa (allaqachon bor) — yangi versiya yaratilmaydi.

Revision ID: 0042
Revises: 0041
"""
import json
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa

revision = '0042'
down_revision = '0041'
branch_labels = None
depends_on = None

NOTE = "D2b: o'zini o'zi band qilganlar — JSHSHIR va karta orqali to'lov bandi"


def upgrade() -> None:
    from app.services.contract_tpl import with_self_employed
    with op.batch_alter_table("customers") as b:
        b.add_column(sa.Column("kind", sa.String(20), nullable=False, server_default="legal"))
        b.add_column(sa.Column("pinfl", sa.String(14), nullable=True))
        b.create_unique_constraint("uq_customers_pinfl", ["pinfl"])

    bind = op.get_bind()
    row = bind.execute(sa.text(
        "SELECT v.template_id, v.blocks FROM contract_template_versions v JOIN contract_templates t ON t.id = v.template_id "
        "WHERE t.provider_id IS NULL AND t.kind = 'main' AND v.is_active = :a ORDER BY v.id DESC LIMIT 1"), {"a": True}).first()
    if not row:
        return
    tid, raw = row
    blocks, changed = with_self_employed(json.loads(raw))
    if not changed:
        return
    nxt = bind.execute(sa.text("SELECT COALESCE(MAX(version), 0) + 1 FROM contract_template_versions WHERE template_id = :t"),
                       {"t": tid}).scalar()
    bind.execute(sa.text("UPDATE contract_template_versions SET is_active = :f WHERE template_id = :t"), {"f": False, "t": tid})
    bind.execute(sa.text("INSERT INTO contract_template_versions (template_id, version, blocks, note, is_active, created_at) "
                         "VALUES (:t, :v, :b, :n, :a, :c)"),
                 {"t": tid, "v": nxt, "b": json.dumps(blocks, ensure_ascii=False), "n": NOTE, "a": True,
                  "c": datetime.now(timezone.utc).replace(tzinfo=None)})


def downgrade() -> None:
    # Eski kod yangi o'rinbosarlarni bilmaydi: D2b versiyasi (unga hech bir shartnoma qulflanmagan bo'lsa) o'chiriladi,
    # oldingi versiya qayta faol bo'ladi
    bind = op.get_bind()
    for vid, tid in bind.execute(sa.text("SELECT id, template_id FROM contract_template_versions WHERE note = :n"), {"n": NOTE}).all():
        if bind.execute(sa.text("SELECT 1 FROM contracts WHERE template_version_id = :v LIMIT 1"), {"v": vid}).first():
            continue
        was_active = bind.execute(sa.text("SELECT is_active FROM contract_template_versions WHERE id = :v"), {"v": vid}).scalar()
        bind.execute(sa.text("DELETE FROM contract_template_versions WHERE id = :v"), {"v": vid})
        if was_active:
            prev = bind.execute(sa.text("SELECT MAX(id) FROM contract_template_versions WHERE template_id = :t"), {"t": tid}).scalar()
            if prev:
                bind.execute(sa.text("UPDATE contract_template_versions SET is_active = :a WHERE id = :v"), {"a": True, "v": prev})
    with op.batch_alter_table("customers") as b:
        b.drop_constraint("uq_customers_pinfl", type_="unique")
        b.drop_column("pinfl")
        b.drop_column("kind")

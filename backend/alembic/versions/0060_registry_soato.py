"""R4: tuman SOATO kodi (reestr qatorlarini o'z tumaniga yo'naltirish), reestr yuklamasini o'chirish belgisi, murojaatda JSHSHIR (14).

districts.soato — 7 raqam (viloyat + tuman); hozirgi reestrdan to'ldiriladi: har tumanda eng ko'p uchragan SOATO boshi,
bir xil boshi ikki tumanda bo'lsa — ko'prog'i bor tumanga (qolgani bo'sh, admin qo'yadi).

Revision ID: 0060
Revises: 0059
"""
import sqlalchemy as sa
from alembic import op

revision = "0060"
down_revision = "0059"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("districts") as b:
        b.add_column(sa.Column("soato", sa.String(7), nullable=True))
    with op.batch_alter_table("registry_batches") as b:
        b.add_column(sa.Column("deleted_at", sa.DateTime(), nullable=True))
        b.add_column(sa.Column("deleted_by_id", sa.Integer(), sa.ForeignKey("users.id", name="fk_registry_batches_deleted_by"), nullable=True))
        b.add_column(sa.Column("deleted_rows", sa.Integer(), nullable=True))
    with op.batch_alter_table("appeals") as b:
        b.alter_column("stir", existing_type=sa.String(9), type_=sa.String(14), existing_nullable=True)
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT district_id, SUBSTR(soato, 1, 7) AS p, COUNT(*) AS n FROM registry_entities "
        "WHERE origin = 'registry' AND soato IS NOT NULL AND LENGTH(soato) >= 7 GROUP BY district_id, SUBSTR(soato, 1, 7)")).all()
    best: dict[int, tuple[str, int]] = {}
    for d, p, n in rows:
        if d not in best or n > best[d][1]:
            best[d] = (p, n)
    owner: dict[str, tuple[int, int]] = {}
    for d, (p, n) in best.items():
        if p not in owner or n > owner[p][1]:
            owner[p] = (d, n)
    for p, (d, _) in owner.items():
        conn.execute(sa.text("UPDATE districts SET soato = :p WHERE id = :d"), {"p": p, "d": d})


def downgrade() -> None:
    with op.batch_alter_table("appeals") as b:
        b.alter_column("stir", existing_type=sa.String(14), type_=sa.String(9), existing_nullable=True)
    with op.batch_alter_table("registry_batches") as b:
        b.drop_column("deleted_rows")
        b.drop_column("deleted_by_id")
        b.drop_column("deleted_at")
    with op.batch_alter_table("districts") as b:
        b.drop_column("soato")

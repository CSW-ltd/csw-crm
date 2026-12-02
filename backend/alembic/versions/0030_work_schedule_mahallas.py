"""GPS PR-D: ish jadvali ↔ mahalla (ТЕХ СВОДКА o'rnida). Mavjud jadval matnlari mahallalarga bir marta bog'lanadi,
topilmagan nomlar `work_schedule.mahallas` izohida qoladi.

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-02 18:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0030'
down_revision = '0029'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "work_schedule_mahallas",
        sa.Column("work_schedule_id", sa.Integer(), sa.ForeignKey("work_schedule.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("mahalla_id", sa.Integer(), sa.ForeignKey("mahallas.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_index("ix_work_schedule_mahallas_mahalla_id", "work_schedule_mahallas", ["mahalla_id"])
    _link_existing()


def _link_existing() -> None:
    """Mavjud jismoniy xizmat qatorlarining matni → mahallalar (agent qoidalari: app/services/gps/names.py)."""
    from app.services.gps.names import mfy_key, resolve_mfy, split_mfy_names
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, district_id, mahallas FROM work_schedule "
                                "WHERE service = 'individual' AND mahallas IS NOT NULL AND mahallas <> ''")).fetchall()
    if not rows:
        return
    by_district: dict[int, dict[str, int]] = {}
    for mid, did, name in conn.execute(sa.text("SELECT id, district_id, name FROM mahallas WHERE is_active = :t"), {"t": True}):
        by_district.setdefault(did, {}).setdefault(mfy_key(name), mid)
    for ws_id, did, text in rows:
        keys = by_district.get(did) or {}
        found, rest = [], []
        for name in split_mfy_names(text):
            k = resolve_mfy(keys, name)
            (found if k else rest).append(keys[k] if k else name)
        if not found:
            continue
        for mid in dict.fromkeys(found):
            conn.execute(sa.text("INSERT INTO work_schedule_mahallas (work_schedule_id, mahalla_id) VALUES (:w, :m)"),
                         {"w": ws_id, "m": mid})
        conn.execute(sa.text("UPDATE work_schedule SET mahallas = :n WHERE id = :w"),
                     {"n": ", ".join(rest)[:500] or None, "w": ws_id})


def downgrade() -> None:
    op.drop_index("ix_work_schedule_mahallas_mahalla_id", table_name="work_schedule_mahallas")
    op.drop_table("work_schedule_mahallas")

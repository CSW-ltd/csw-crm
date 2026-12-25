"""Koordinatalar DOUBLE (2026-12-25): MySQL FLOAT o'qilganda 6 ta raqamgacha yaxlitlanadi (72.33619 → 72.3362, ~5 m gacha xato).
FLOAT ichida saqlangan qiymat aniqroq — DOUBLE'ga o'tganda eski yozuvlar ham ~0.5 m gacha aniqlashadi, 6 xonaga yaxlitlanadi.
Eski kod DOUBLE ustun bilan ham ishlaydi (orqaga qaytish xavfsiz).

Revision ID: 0083
Revises: 0082
"""
import sqlalchemy as sa
from alembic import op

revision = "0083"
down_revision = "0082"
branch_labels = None
depends_on = None

# jadval → (ustunlar, nullable)
COLS = {
    "shifts": (("last_lat", "last_lng"), True), "customers": (("lat", "lng"), True), "sites": (("lat", "lng"), True),
    "vehicle_positions": (("lat", "lng"), False), "vehicle_tracks": (("lat", "lng"), False),
    "geozones": (("min_lat", "max_lat", "min_lng", "max_lng"), False), "acts": (("lat", "lng"), False), "act_files": (("lat", "lng"), True),
}


def _to(old: sa.types.TypeEngine, new: sa.types.TypeEngine) -> None:
    for table, (cols, nullable) in COLS.items():
        with op.batch_alter_table(table) as b:
            for c in cols:
                b.alter_column(c, existing_type=old, type_=new, existing_nullable=nullable)


def upgrade() -> None:
    _to(sa.Float(), sa.Double())
    for table, (cols, _) in COLS.items():
        if table != "geozones":  # chegara to'rtburchagi yaxlitlansa shakldan kichrayib qolishi mumkin
            op.execute(f"UPDATE {table} SET " + ", ".join(f"{c} = ROUND({c}, 6)" for c in cols))


def downgrade() -> None:
    _to(sa.Double(), sa.Float())

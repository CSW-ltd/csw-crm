"""GPS PR-C: jonli joylashuv — vehicle_positions'ga tezlik/yo'nalish, vehicle_tracks (mashina izi, 6 oy)

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-02 12:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0029'
down_revision = '0028'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("vehicle_positions") as b:
        b.add_column(sa.Column("speed", sa.Float(), nullable=True))
        b.add_column(sa.Column("course", sa.Integer(), nullable=True))
    op.create_table(
        "vehicle_tracks",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("vehicle_id", sa.Integer(), sa.ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("speed", sa.Float(), nullable=True),
        sa.Column("course", sa.Integer(), nullable=True),
    )
    op.create_index("ix_vehicle_tracks_vehicle_at", "vehicle_tracks", ["vehicle_id", "at"])
    op.create_index("ix_vehicle_tracks_at", "vehicle_tracks", ["at"])


def downgrade() -> None:
    op.drop_index("ix_vehicle_tracks_at", table_name="vehicle_tracks")
    op.drop_index("ix_vehicle_tracks_vehicle_at", table_name="vehicle_tracks")
    op.drop_table("vehicle_tracks")
    with op.batch_alter_table("vehicle_positions") as b:
        b.drop_column("course")
        b.drop_column("speed")

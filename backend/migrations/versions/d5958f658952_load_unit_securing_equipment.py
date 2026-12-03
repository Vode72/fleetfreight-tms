"""load unit securing equipment

D108: a load unit records its cargo securing equipment for load planning: the number of lashing
points, their rated capacity (daN), the number of load lock bars carried and whether anti-slip
mats are carried. All are optional; NULL = not known (Plan Check: OPEN). The EN 12642 XL body
(`xl_certified`) already exists.

The downgrade drops the four columns and with them any recorded securing equipment.

Revision ID: d5958f658952
Revises: 1812f9ba9c10
Create Date: 2026-12-03 10:54:31.998251
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'd5958f658952'
down_revision: str | None = '1812f9ba9c10'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SECURING_CHECK = (
    "(lashing_point_count IS NULL OR lashing_point_count >= 0)"
    " AND (lashing_point_capacity_dan IS NULL OR lashing_point_capacity_dan > 0)"
    " AND (load_lock_bars IS NULL OR load_lock_bars >= 0)"
)


def upgrade() -> None:
    op.add_column('load_units', sa.Column('lashing_point_count', sa.Integer(), nullable=True))
    op.add_column(
        'load_units', sa.Column('lashing_point_capacity_dan', sa.Integer(), nullable=True)
    )
    op.add_column('load_units', sa.Column('load_lock_bars', sa.Integer(), nullable=True))
    op.add_column('load_units', sa.Column('anti_slip_mats', sa.Boolean(), nullable=True))
    op.create_check_constraint('ck_load_units_securing', 'load_units', _SECURING_CHECK)


def downgrade() -> None:
    op.drop_constraint('ck_load_units_securing', 'load_units', type_='check')
    op.drop_column('load_units', 'anti_slip_mats')
    op.drop_column('load_units', 'load_lock_bars')
    op.drop_column('load_units', 'lashing_point_capacity_dan')
    op.drop_column('load_units', 'lashing_point_count')

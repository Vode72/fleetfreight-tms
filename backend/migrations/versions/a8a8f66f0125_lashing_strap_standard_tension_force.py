"""lashing strap standard tension force

D108 (extended 3.12.2026): the standard tension force STF (daN) of the lashing straps carried,
next to their lashing capacity LC. Top-over (friction) lashing is sized by STF, direct lashing by
LC. Optional; NULL = not known (Plan Check: OPEN). The downgrade drops the column and its values.

Revision ID: a8a8f66f0125
Revises: cd1e85922756
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'a8a8f66f0125'
down_revision: str | None = 'cd1e85922756'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('load_units', sa.Column('lashing_strap_stf_dan', sa.Integer(), nullable=True))
    op.create_check_constraint(
        'ck_load_units_strap_stf',
        'load_units',
        "lashing_strap_stf_dan IS NULL OR lashing_strap_stf_dan > 0",
    )


def downgrade() -> None:
    op.drop_constraint('ck_load_units_strap_stf', 'load_units', type_='check')
    op.drop_column('load_units', 'lashing_strap_stf_dan')

"""load unit extras and tail lift on semi-trailers

- D113 (replaces D25): a semi-trailer may have a tail lift, so ck_load_units_semi_trailer_no_tail_lift
  goes.
- D108 (extended): lashing straps carried (count) and their lashing capacity LC (daN).
- D111: tail lift lifting capacity (kg, only with a tail lift) and a pallet jack carried.
- D76 / D27: a reefer unit records whether it can be plugged in (shore power at the quay, on the
  vessel and at terminals). Existing electric and hybrid units (a hybrid being a diesel unit with
  electric standby) are plugged-in capable; diesel units stay unknown. This is derived from each
  row's own power source, not demo data.

All new values are optional; NULL = not known (Plan Check: OPEN). The downgrade stops while a
semi-trailer has a tail lift, because the old CHECK would refuse it; otherwise it drops the new
columns and the values recorded in them.

Revision ID: cd1e85922756
Revises: d5958f658952
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'cd1e85922756'
down_revision: str | None = 'd5958f658952'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint('ck_load_units_semi_trailer_no_tail_lift', 'load_units', type_='check')
    op.add_column('load_units', sa.Column('lashing_strap_count', sa.Integer(), nullable=True))
    op.add_column(
        'load_units', sa.Column('lashing_strap_capacity_dan', sa.Integer(), nullable=True)
    )
    op.add_column('load_units', sa.Column('tail_lift_capacity_kg', sa.Integer(), nullable=True))
    op.add_column('load_units', sa.Column('pallet_jack', sa.Boolean(), nullable=True))
    op.create_check_constraint(
        'ck_load_units_straps',
        'load_units',
        "(lashing_strap_count IS NULL OR lashing_strap_count >= 0)"
        " AND (lashing_strap_capacity_dan IS NULL OR lashing_strap_capacity_dan > 0)",
    )
    op.create_check_constraint(
        'ck_load_units_tail_lift_capacity',
        'load_units',
        "tail_lift_capacity_kg IS NULL OR (tail_lift AND tail_lift_capacity_kg > 0)",
    )
    op.add_column('reefer_units', sa.Column('plug_in_capable', sa.Boolean(), nullable=True))
    op.execute(
        "UPDATE reefer_units SET plug_in_capable = true"
        " WHERE power_source IN ('electric', 'hybrid')"
    )


def downgrade() -> None:
    semis = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT count(*) FROM load_units"
                " WHERE coupling_type = 'semi_trailer' AND tail_lift"
            )
        )
        .scalar_one()
    )
    if semis:
        raise RuntimeError(
            f"cannot downgrade: {semis} semi-trailer(s) have a tail lift (D113); change them first"
        )
    op.drop_column('reefer_units', 'plug_in_capable')
    op.drop_constraint('ck_load_units_tail_lift_capacity', 'load_units', type_='check')
    op.drop_constraint('ck_load_units_straps', 'load_units', type_='check')
    op.drop_column('load_units', 'pallet_jack')
    op.drop_column('load_units', 'tail_lift_capacity_kg')
    op.drop_column('load_units', 'lashing_strap_capacity_dan')
    op.drop_column('load_units', 'lashing_strap_count')
    op.create_check_constraint(
        'ck_load_units_semi_trailer_no_tail_lift',
        'load_units',
        "coupling_type IS DISTINCT FROM 'semi_trailer' OR NOT tail_lift",
    )

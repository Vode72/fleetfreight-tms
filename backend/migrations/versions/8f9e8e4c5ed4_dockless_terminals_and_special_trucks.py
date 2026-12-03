"""dockless terminals and special trucks

D103 (replaces D32): a terminal may have no loading docks; the field stays required (0 or more).
D104: a rigid truck may have a fifth wheel (also a low one) and a tractor a drawbar hitch; the
three type CHECKs go, and the fifth wheel keeps its position rule for both types.

The downgrade stops while a dockless terminal or a special truck exists, because the old CHECKs
would refuse those rows; change or archive them first.

Revision ID: 8f9e8e4c5ed4
Revises: 10744b89c6a5
Create Date: 2026-12-03 08:57:01.438840
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '8f9e8e4c5ed4'
down_revision: str | None = '10744b89c6a5'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TERMINAL_FIELDS = (
    "(type = 'terminal' AND loading_docks IS NOT NULL AND loading_docks >= {min_docks}"
    " AND cold_storage IS NOT NULL"
    " AND (reefer_plug_count IS NULL OR reefer_plug_count >= 0)"
    " AND (cold_storage OR (temperature_min IS NULL AND temperature_max IS NULL))"
    " AND (temperature_min IS NULL OR temperature_max IS NULL"
    " OR temperature_min <= temperature_max))"
    " OR (type <> 'terminal' AND loading_docks IS NULL AND cold_storage IS NULL"
    " AND temperature_min IS NULL AND temperature_max IS NULL"
    " AND reefer_plug_count IS NULL)"
)


def upgrade() -> None:
    op.drop_constraint('ck_locations_terminal_fields', 'locations', type_='check')
    op.create_check_constraint(
        'ck_locations_terminal_fields', 'locations', _TERMINAL_FIELDS.format(min_docks=0)
    )
    op.drop_constraint('ck_trucks_fifth_wheel', 'trucks', type_='check')
    op.create_check_constraint(
        'ck_trucks_fifth_wheel',
        'trucks',
        "fifth_wheel_from_front_m IS NULL"
        " OR (fifth_wheel_from_front_m > 0 AND fifth_wheel_from_front_m <= length_m)",
    )
    op.drop_constraint('ck_trucks_low_fifth_wheel_tractor', 'trucks', type_='check')
    op.drop_constraint('ck_trucks_drawbar_hitch_rigid', 'trucks', type_='check')


def downgrade() -> None:
    conn = op.get_bind()
    dockless = conn.execute(
        sa.text("SELECT count(*) FROM locations WHERE type = 'terminal' AND loading_docks = 0")
    ).scalar_one()
    special = conn.execute(
        sa.text(
            "SELECT count(*) FROM trucks WHERE"
            " (type <> 'tractor' AND (fifth_wheel_from_front_m IS NOT NULL OR low_fifth_wheel))"
            " OR (type <> 'rigid_truck' AND drawbar_hitch)"
        )
    ).scalar_one()
    if dockless or special:
        raise RuntimeError(
            f"cannot downgrade: {dockless} dockless terminal(s) and {special} special truck(s)"
            " exist (D103, D104); change them first"
        )
    op.create_check_constraint(
        'ck_trucks_drawbar_hitch_rigid', 'trucks', "NOT drawbar_hitch OR type = 'rigid_truck'"
    )
    op.create_check_constraint(
        'ck_trucks_low_fifth_wheel_tractor', 'trucks', "NOT low_fifth_wheel OR type = 'tractor'"
    )
    op.drop_constraint('ck_trucks_fifth_wheel', 'trucks', type_='check')
    op.create_check_constraint(
        'ck_trucks_fifth_wheel',
        'trucks',
        "fifth_wheel_from_front_m IS NULL OR (type = 'tractor' AND fifth_wheel_from_front_m > 0"
        " AND fifth_wheel_from_front_m <= length_m)",
    )
    op.drop_constraint('ck_locations_terminal_fields', 'locations', type_='check')
    op.create_check_constraint(
        'ck_locations_terminal_fields', 'locations', _TERMINAL_FIELDS.format(min_docks=1)
    )

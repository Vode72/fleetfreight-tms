"""terminal forklift and mobile ramp

D106: a terminal records whether it has a forklift (the existing forklift_available column, so far
for customer sites only) and a mobile loading ramp (new column, terminals only). NULL = unknown.
The tail lift need stays a customer site field.

The downgrade drops the ramp column and clears forklift values on terminals, because the old CHECK
allows them on customer sites only; that terminal data is lost.

Revision ID: 1812f9ba9c10
Revises: 8f9e8e4c5ed4
Create Date: 2026-12-03 10:09:08.864782
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '1812f9ba9c10'
down_revision: str | None = '8f9e8e4c5ed4'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('locations', sa.Column('mobile_ramp_available', sa.Boolean(), nullable=True))
    op.drop_constraint('ck_locations_site_features_customer_site_only', 'locations', type_='check')
    op.create_check_constraint(
        'ck_locations_forklift_site_or_terminal',
        'locations',
        "type IN ('customer_site', 'terminal') OR forklift_available IS NULL",
    )
    op.create_check_constraint(
        'ck_locations_tail_lift_customer_site_only',
        'locations',
        "type = 'customer_site' OR tail_lift_required IS NULL",
    )
    op.create_check_constraint(
        'ck_locations_mobile_ramp_terminal_only',
        'locations',
        "type = 'terminal' OR mobile_ramp_available IS NULL",
    )


def downgrade() -> None:
    op.drop_constraint('ck_locations_mobile_ramp_terminal_only', 'locations', type_='check')
    op.drop_constraint('ck_locations_tail_lift_customer_site_only', 'locations', type_='check')
    op.drop_constraint('ck_locations_forklift_site_or_terminal', 'locations', type_='check')
    op.execute("UPDATE locations SET forklift_available = NULL WHERE type = 'terminal'")
    op.create_check_constraint(
        'ck_locations_site_features_customer_site_only',
        'locations',
        "type = 'customer_site' OR (forklift_available IS NULL AND tail_lift_required IS NULL)",
    )
    op.drop_column('locations', 'mobile_ramp_available')

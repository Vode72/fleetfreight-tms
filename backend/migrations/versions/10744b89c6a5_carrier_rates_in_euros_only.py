"""carrier rates in euros only

D98 (Ehdotus 1.12.2026, tarkennus): subcontractor prices are always in euros, so a carrier's
rate period accepts only EUR. The currency column stays (the default was already EUR); its CHECK
narrows from any ISO 4217 code to 'EUR'. The upgrade stops if a non-EUR rate exists.

Revision ID: 10744b89c6a5
Revises: fe88a53ffce9
Create Date: 2026-12-01 11:52:32.428677
"""

from collections.abc import Sequence

from alembic import op

revision: str = '10744b89c6a5'
down_revision: str | None = 'fe88a53ffce9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint('ck_carrier_rates_currency', 'carrier_rates', type_='check')
    op.create_check_constraint('ck_carrier_rates_currency', 'carrier_rates', "currency = 'EUR'")


def downgrade() -> None:
    op.drop_constraint('ck_carrier_rates_currency', 'carrier_rates', type_='check')
    op.create_check_constraint(
        'ck_carrier_rates_currency', 'carrier_rates', "currency ~ '^[A-Z]{3}$'"
    )

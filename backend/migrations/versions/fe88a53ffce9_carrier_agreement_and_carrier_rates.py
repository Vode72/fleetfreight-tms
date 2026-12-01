"""carrier agreement and carrier rates

D98 (Ehdotus 1.12.2026; scope approved by Toni 1.12.2026). Does not edit earlier revisions.

Schema:
- carriers.agreement: contract or spot for a subcontractor, NULL for the own carrier (the
  own / contract / spot marker next to a tractor's registration). Existing subcontractor rows
  get 'contract' so the new CHECK holds; change a row to 'spot' by hand where needed.
- carrier_rates: a carrier's domestic km price (`*_e4` per km) and minimum charge per Job
  (`*_cents`) in validity periods (D67, both ends inclusive, NULL = open-ended); periods of one
  carrier never overlap. The price itself is calculated in domain.carrier_rates.

Downgrade drops the agreement column and the rate table WITH their rows.

Revision ID: fe88a53ffce9
Revises: 6b0acbaf3f8c
Create Date: 2026-12-01 07:45:42.773264
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'fe88a53ffce9'
down_revision: str | None = '6b0acbaf3f8c'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('carrier_rates',
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('carrier_id', sa.UUID(), nullable=False),
    sa.Column('valid_from', sa.Date(), nullable=False),
    sa.Column('valid_until', sa.Date(), nullable=True),
    sa.Column('km_price_e4', sa.Integer(), nullable=False),
    sa.Column('minimum_charge_cents', sa.Integer(), nullable=False),
    sa.Column('currency', sa.String(length=3), server_default=sa.text("'EUR'"), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    postgresql.ExcludeConstraint((sa.column('carrier_id'), '='), (sa.text("daterange(valid_from, valid_until, '[]')"), '&&'), using='gist', name='ex_carrier_rates_no_overlap'),
    sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name='ck_carrier_rates_currency'),
    sa.CheckConstraint('km_price_e4 >= 0 AND minimum_charge_cents >= 0', name='ck_carrier_rates_amounts'),
    sa.CheckConstraint('valid_until IS NULL OR valid_from <= valid_until', name='ck_carrier_rates_period'),
    sa.ForeignKeyConstraint(['carrier_id'], ['carriers.id'], name='fk_carrier_rates_carrier_id', ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_carrier_rates_carrier_id', 'carrier_rates', ['carrier_id'], unique=False)
    op.add_column('carriers', sa.Column('agreement', sa.String(length=10), nullable=True))
    op.execute("UPDATE carriers SET agreement = 'contract' WHERE type <> 'own'")
    op.create_check_constraint(
        'ck_carriers_agreement',
        'carriers',
        "agreement IS NULL OR agreement IN ('contract', 'spot')",
    )
    op.create_check_constraint(
        'ck_carriers_agreement_by_type', 'carriers', "(type = 'own') = (agreement IS NULL)"
    )


def downgrade() -> None:
    op.drop_constraint('ck_carriers_agreement_by_type', 'carriers', type_='check')
    op.drop_constraint('ck_carriers_agreement', 'carriers', type_='check')
    op.drop_column('carriers', 'agreement')
    op.drop_index('ix_carrier_rates_carrier_id', table_name='carrier_rates')
    op.drop_table('carrier_rates')

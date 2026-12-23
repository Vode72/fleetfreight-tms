"""the change log of departments and places

- audit_log.entity_type also takes 'department' (D148: the maintained list) and 'location' (the
  place form of the next PR); 'customer' is already there

No row is changed. The downgrade is refused while the change log has rows of the new types: the
log is append-only, so they cannot be removed.

Revision ID: d5a92c7e4f18
Revises: c4d81f6e2b37
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "d5a92c7e4f18"
down_revision: str | None = "c4d81f6e2b37"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "ck_audit_log_entity_type"
# Written out, like every CHECK of a finished revision (tests/test_domain_orders.py).
_OLD = (
    "entity_type IN ('carrier', 'customer', 'dangerous_goods', 'hold', 'job', 'leg', 'node',"
    " 'node_appointment', 'order', 'order_line', 'temperature_requirements', 'trip')"
)
_NEW = (
    "entity_type IN ('carrier', 'customer', 'dangerous_goods', 'department', 'hold', 'job', 'leg',"
    " 'location', 'node', 'node_appointment', 'order', 'order_line', 'temperature_requirements',"
    " 'trip')"
)


def _replace_check(rule: str) -> None:
    op.drop_constraint(_NAME, "audit_log", type_="check")
    op.create_check_constraint(_NAME, "audit_log", rule)


def upgrade() -> None:
    _replace_check(_NEW)


def downgrade() -> None:
    op.execute(
        """
        DO $guard$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM audit_log WHERE entity_type IN ('department', 'location')
            ) THEN
                RAISE EXCEPTION 'downgrade refused: audit_log has rows of departments or places'
                    USING ERRCODE = 'restrict_violation';
            END IF;
        END
        $guard$
        """
    )
    _replace_check(_OLD)

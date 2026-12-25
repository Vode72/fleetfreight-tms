"""the change log of contacts and the contact role 'customs'

- audit_log.entity_type also takes 'contact' (D150: maintenance of contact persons)
- contacts.role also takes 'customs' (who is contacted about customs clearance)

No row is changed. The downgrade is refused while the change log has rows of contacts (the log is
append-only, so they cannot be removed) or a contact has the new role.

Revision ID: e6c13b8a5f27
Revises: d5a92c7e4f18
Create Date: 2026-12-25
"""

from collections.abc import Sequence

from alembic import op

revision: str = "e6c13b8a5f27"
down_revision: str | None = "d5a92c7e4f18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ENTITY = "ck_audit_log_entity_type"
_ROLE = "ck_contacts_role"
# Written out, like every CHECK of a finished revision (tests/test_domain_orders.py).
_OLD_ENTITY = (
    "entity_type IN ('carrier', 'customer', 'dangerous_goods', 'department', 'hold', 'job', 'leg',"
    " 'location', 'node', 'node_appointment', 'order', 'order_line', 'temperature_requirements',"
    " 'trip')"
)
_NEW_ENTITY = (
    "entity_type IN ('carrier', 'contact', 'customer', 'dangerous_goods', 'department', 'hold',"
    " 'job', 'leg', 'location', 'node', 'node_appointment', 'order', 'order_line',"
    " 'temperature_requirements', 'trip')"
)
_OLD_ROLE = "role IN ('invoicing', 'operations', 'orders', 'other', 'site')"
_NEW_ROLE = "role IN ('customs', 'invoicing', 'operations', 'orders', 'other', 'site')"


def _replace_check(name: str, table: str, rule: str) -> None:
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, rule)


def upgrade() -> None:
    _replace_check(_ENTITY, "audit_log", _NEW_ENTITY)
    _replace_check(_ROLE, "contacts", _NEW_ROLE)


def downgrade() -> None:
    op.execute(
        """
        DO $guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM audit_log WHERE entity_type = 'contact') THEN
                RAISE EXCEPTION 'downgrade refused: audit_log has rows of contacts'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF EXISTS (SELECT 1 FROM contacts WHERE role = 'customs') THEN
                RAISE EXCEPTION 'downgrade refused: contacts have the role customs'
                    USING ERRCODE = 'restrict_violation';
            END IF;
        END
        $guard$
        """
    )
    _replace_check(_ROLE, "contacts", _OLD_ROLE)
    _replace_check(_ENTITY, "audit_log", _OLD_ENTITY)

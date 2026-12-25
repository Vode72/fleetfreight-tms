"""Field-level change log (D129, D116, D131). Pure domain module.

The `audit_log` table is append-only. Its rows are made here from the old and the new values of
an entity, and the service layer writes them in the same transaction as the change itself, all
rows of one save sharing a `request_id` (`db/audit_log.py`).

Row kinds (`AuditAction`):
- update: one row per changed field, `field` set, old and new value both present (a JSON null
  means "no value");
- create: one row with the new values of the whole entity in `new_value`;
- delete: one row with all the old values in `old_value` (a deleted draft, D131). The row stays
  although its target is gone, so `entity_id` has no foreign key.

Personal data stays out of the log (D150): rows of the log cannot be changed or removed, so an
anonymised contact would live on in it. The values of `PERSONAL_FIELDS` are replaced by `REDACTED`
here, for every row kind; the log still tells that the field changed, who did it and when.

Values are made JSON-safe by `to_json`: Decimal and dates become strings (a Decimal as plain
digits, never through float), enums their values, UUIDs strings. Values are compared before they
are converted, so Decimal('1.50') -> Decimal('1.5') is no change; the comparison is type-aware
for booleans, so True -> 1 and 0 -> False are changes although Python calls them equal.
"""

import uuid
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from decimal import Decimal
from enum import Enum, StrEnum
from typing import Any

# A JSON value: None, bool, int, str, list or dict of those.
JsonValue = Any


class AuditEntityType(StrEnum):
    ORDER = "order"
    ORDER_LINE = "order_line"
    DANGEROUS_GOODS = "dangerous_goods"
    TEMPERATURE_REQUIREMENTS = "temperature_requirements"
    TRIP = "trip"
    NODE = "node"
    LEG = "leg"
    JOB = "job"
    HOLD = "hold"
    NODE_APPOINTMENT = "node_appointment"
    CUSTOMER = "customer"
    CARRIER = "carrier"
    DEPARTMENT = "department"
    LOCATION = "location"
    CONTACT = "contact"


class AuditAction(StrEnum):
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"


# Maintained by the system on every save: logging a change of them would only repeat the log's own
# columns. A deletion mark still keeps them (who created the row and when it was last saved).
IGNORED_FIELDS: frozenset[str] = frozenset({"created_at", "updated_at", "created_by", "updated_by"})

PERSONAL_FIELDS: Mapping[AuditEntityType, frozenset[str]] = {
    AuditEntityType.CONTACT: frozenset({"name", "title", "phone", "email"}),
}
# In place of a personal value, given or missing alike.
REDACTED: JsonValue = {"redacted": True}


@dataclass(frozen=True)
class AuditEntry:
    entity_type: AuditEntityType
    entity_id: uuid.UUID
    action: AuditAction
    field: str | None
    # Absent (SQL NULL) for create's old value and delete's new value; a JSON null otherwise.
    old_value: JsonValue
    new_value: JsonValue
    has_old: bool
    has_new: bool
    # Why, where the change needs one (moving an order to another department, D141).
    reason: str | None = None


def to_json(value: object) -> JsonValue:
    """A JSON-safe copy of a value."""
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, Enum):
        return to_json(value.value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("a non-finite Decimal has no JSON form")
        return format(value, "f")
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("audit timestamps must be timezone-aware")
        return value.astimezone(UTC).isoformat()
    if isinstance(value, date | time):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Mapping):
        return {str(k): to_json(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        items = [to_json(v) for v in value]
        return sorted(items, key=str) if isinstance(value, set | frozenset) else items
    raise TypeError(f"cannot log a value of type {type(value).__name__}")


def _same(old: object, new: object) -> bool:
    """Equal values; a bool never equals a non-bool (Python: True == 1)."""
    if isinstance(old, bool) != isinstance(new, bool):
        return False
    return bool(old == new)


def _logged(entity_type: AuditEntityType, field: str, value: object) -> JsonValue:
    if field in PERSONAL_FIELDS.get(entity_type, ()):
        return dict(REDACTED)
    return to_json(value)


def _snapshot(
    entity_type: AuditEntityType, values: Mapping[str, object], ignored: Collection[str]
) -> dict[str, JsonValue]:
    return {k: _logged(entity_type, k, v) for k, v in values.items() if k not in ignored}


def update_entries(
    entity_type: AuditEntityType,
    entity_id: uuid.UUID,
    old: Mapping[str, object],
    new: Mapping[str, object],
    ignored: Collection[str] = IGNORED_FIELDS,
) -> list[AuditEntry]:
    """One entry per field whose value differs. Both mappings must have the same keys."""
    if old.keys() != new.keys():
        raise ValueError("old and new values must describe the same fields")
    entries = []
    for field in sorted(old):
        if field in ignored or _same(old[field], new[field]):
            continue
        entries.append(
            AuditEntry(
                entity_type,
                entity_id,
                AuditAction.UPDATE,
                field,
                _logged(entity_type, field, old[field]),
                _logged(entity_type, field, new[field]),
                has_old=True,
                has_new=True,
            )
        )
    return entries


def create_entry(
    entity_type: AuditEntityType,
    entity_id: uuid.UUID,
    values: Mapping[str, object],
    ignored: Collection[str] = IGNORED_FIELDS,
) -> AuditEntry:
    return AuditEntry(
        entity_type,
        entity_id,
        AuditAction.CREATE,
        None,
        None,
        _snapshot(entity_type, values, ignored),
        has_old=False,
        has_new=True,
    )


def delete_entry(
    entity_type: AuditEntityType,
    entity_id: uuid.UUID,
    old_values: Mapping[str, object],
    ignored: Collection[str] = (),
) -> AuditEntry:
    """The deletion mark with all the old values, the audit columns included (D131)."""
    return AuditEntry(
        entity_type,
        entity_id,
        AuditAction.DELETE,
        None,
        _snapshot(entity_type, old_values, ignored),
        None,
        has_old=True,
        has_new=False,
    )


def new_request_id() -> uuid.UUID:
    """Group the entries of one save; the service creates one per request."""
    return uuid.uuid4()

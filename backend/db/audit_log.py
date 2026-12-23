"""Writing the change log (D129). The database half of `domain.audit`.

The entries are written in the same transaction as the change they describe, so a rolled-back
change leaves no log and a committed one always has it.
"""

import uuid
from collections.abc import Iterable

from sqlalchemy import null
from sqlalchemy.orm import Session

from db.models import AuditLog
from domain.audit import AuditEntry


def write_audit(
    session: Session,
    entries: Iterable[AuditEntry],
    *,
    changed_by: uuid.UUID | None,
    request_id: uuid.UUID,
) -> int:
    """Add the entries to the session (the caller commits) and return how many there were.

    `changed_by` is the user, or None for a change made by the system. An absent value (a
    create's old value, a delete's new one) is stored as SQL NULL, a missing value as JSON null.
    """
    count = 0
    for entry in entries:
        session.add(
            AuditLog(
                entity_type=entry.entity_type.value,
                entity_id=entry.entity_id,
                action=entry.action.value,
                field=entry.field,
                old_value=entry.old_value if entry.has_old else null(),
                new_value=entry.new_value if entry.has_new else null(),
                reason=entry.reason,
                changed_by=changed_by,
                request_id=request_id,
            )
        )
        count += 1
    session.flush()
    return count

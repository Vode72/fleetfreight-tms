"""Order persistence helpers of 2C-1a: values for the change log and the deletion of a draft.

The API of 2C-1b builds on these. Domain rules stay in `domain.order_states` and friends.
"""

import uuid
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from db.audit_log import write_audit
from db.models import DangerousGood, Order, OrderLine, TemperatureRequirement
from domain.audit import AuditEntityType, delete_entry, new_request_id
from domain.order_states import OrderStatus, ensure_deletable


def column_values(row: object) -> dict[str, Any]:
    """The column values of a mapped row, for a change log entry."""
    mapper = row.__mapper__  # type: ignore[attr-defined]
    return {column.key: getattr(row, column.key) for column in mapper.column_attrs}


def delete_order(
    session: Session, order_id: uuid.UUID, *, changed_by: uuid.UUID | None
) -> uuid.UUID:
    """Delete a draft or a quote and leave a deletion mark with the old values in the change log.

    One mark per deleted row: the order, each line, each dangerous goods row and the temperature
    requirement (D129, D131). The marks keep their `entity_id` without a foreign key, so they
    outlive the rows. Raises `NotDeletable` (API: 409) for any other state. Returns the request id
    of the log entries. The caller commits; both the deletion and the log are in its transaction.
    """
    order = session.get(Order, order_id, with_for_update=True)
    if order is None:
        raise LookupError(f"no order {order_id}")
    ensure_deletable(OrderStatus(order.status))

    request_id = new_request_id()
    children: list[tuple[AuditEntityType, Any]] = [
        (AuditEntityType.ORDER_LINE, line)
        for line in session.scalars(
            select(OrderLine).where(OrderLine.order_id == order_id).order_by(OrderLine.line_no)
        )
    ]
    children += [
        (AuditEntityType.DANGEROUS_GOODS, dg)
        for dg in session.scalars(select(DangerousGood).where(DangerousGood.order_id == order_id))
    ]
    children += [
        (AuditEntityType.TEMPERATURE_REQUIREMENTS, temp)
        for temp in session.scalars(
            select(TemperatureRequirement).where(TemperatureRequirement.order_id == order_id)
        )
    ]
    entries = [delete_entry(kind, row.id, column_values(row)) for kind, row in children]
    entries.append(delete_entry(AuditEntityType.ORDER, order.id, column_values(order)))
    write_audit(session, entries, changed_by=changed_by, request_id=request_id)

    # Children first: the composite foreign key from dangerous goods to the lines is not cascaded.
    for table in (DangerousGood, OrderLine, TemperatureRequirement):
        session.execute(delete(table).where(table.order_id == order_id))
    session.delete(order)
    session.flush()
    return request_id

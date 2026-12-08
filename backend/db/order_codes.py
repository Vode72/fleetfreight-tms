"""Reserving the next order code (D130, T1). The database half of `domain.order_codes`.

The number is taken from `order_code_counters` with a row lock inside the confirming
transaction. Another confirmation waits for the lock; if the transaction rolls back, the number
goes back with it, so the series has no gaps. Call it only in the transaction that also saves
the order's new state and code, never earlier. Reserve the code before changing the order's
fields: the queries here flush the session, and a half-changed order breaks its CHECK constraints.
"""

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.models import OrderCodeCounter
from domain.order_codes import SERIES, format_order_code


def allocate_order_code(session: Session) -> str:
    """Reserve and return the next order code of the series (`FF-000001`, ...).

    The series row is created on first use. The caller commits (or rolls back) the transaction.
    """
    session.execute(insert(OrderCodeCounter).values(series=SERIES).on_conflict_do_nothing())
    number = session.execute(
        select(OrderCodeCounter.next_number)
        .where(OrderCodeCounter.series == SERIES)
        .with_for_update()
    ).scalar_one()
    session.execute(
        update(OrderCodeCounter)
        .where(OrderCodeCounter.series == SERIES)
        .values(next_number=number + 1)
    )
    return format_order_code(number)

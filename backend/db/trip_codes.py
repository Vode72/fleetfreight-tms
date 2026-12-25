"""Reserving the next trip code (D146). The database half of `domain.trip_codes`.

The number is taken from `trip_code_counters` with a row lock inside the confirming
transaction. Another confirmation waits for the lock; if the transaction rolls back, the number
goes back with it, so the series has no gaps. Call it only in the transaction that also saves
the trip's new state and code, never earlier. Reserve the code before changing the trip's
fields: the queries here flush the session, and a half-changed trip breaks its CHECK constraints.
"""

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.models import TripCodeCounter
from domain.trip_codes import SERIES, format_trip_code


def allocate_trip_code(session: Session) -> str:
    """Reserve and return the next trip code of the series (`TR-000001`, ...).

    The series row is created on first use. The caller commits (or rolls back) the transaction.
    """
    session.execute(insert(TripCodeCounter).values(series=SERIES).on_conflict_do_nothing())
    number = session.execute(
        select(TripCodeCounter.next_number)
        .where(TripCodeCounter.series == SERIES)
        .with_for_update()
    ).scalar_one()
    session.execute(
        update(TripCodeCounter)
        .where(TripCodeCounter.series == SERIES)
        .values(next_number=number + 1)
    )
    return format_trip_code(number)

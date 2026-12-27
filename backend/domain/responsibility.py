"""Who is responsible for a trip (D119). Pure domain module.

A planner takes a trip, gives it to another planner or hands it back to the common queue. Each
period is a row of its own (`trip_responsibilities`), so the changes stay as history, and the
person responsible now is the one of the open period; the trip itself has no such column. Moving a
trip from someone else asks for a confirmation first (one's own trip is given away without), and
closing or cancelling the trip ends the open period.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from domain.roles import Role
from domain.trip_states import TripStatus


class ResponsibilityEnd(StrEnum):
    HANDBACK = "handback"
    TAKEN_OVER = "taken_over"
    TRIP_CLOSED = "trip_closed"
    TRIP_CANCELLED = "trip_cancelled"


END_BY_TRIP_STATUS: dict[TripStatus, ResponsibilityEnd] = {
    TripStatus.CLOSED: ResponsibilityEnd.TRIP_CLOSED,
    TripStatus.CANCELLED: ResponsibilityEnd.TRIP_CANCELLED,
}


@dataclass(frozen=True)
class ResponsibilityPeriod:
    user_id: uuid.UUID
    started_at: datetime
    ended_at: datetime | None = None


class ResponsibilityProblem(StrEnum):
    ROLE = "role"  # a viewer neither takes nor hands back, nor is made responsible
    TRIP_ENDED = "trip_ended"
    ALREADY_RESPONSIBLE = "already_responsible"
    TAKEN = "taken"  # someone else has it: confirm the takeover
    NOT_RESPONSIBLE = "not_responsible"


class ResponsibilityNotAllowed(ValueError):
    code = "responsibility_not_allowed"

    def __init__(self, problem: ResponsibilityProblem) -> None:
        super().__init__(f"the responsibility cannot change: {problem.value}")
        self.problem = problem


def may_be_responsible(role: Role) -> bool:
    return role in (Role.ADMIN, Role.PLANNER)


def current(periods: Sequence[ResponsibilityPeriod]) -> ResponsibilityPeriod | None:
    open_periods = [p for p in periods if p.ended_at is None]
    if len(open_periods) > 1:
        raise ValueError("a trip has at most one open period")
    return open_periods[0] if open_periods else None


def take(
    trip_status: TripStatus,
    periods: Sequence[ResponsibilityPeriod],
    *,
    actor_id: uuid.UUID,
    actor_role: Role,
    user_id: uuid.UUID,
    user_role: Role,
    takeover_confirmed: bool = False,
) -> ResponsibilityEnd | None:
    """Check that `user_id` may take the trip. The actor is the user, or any planner who gives
    the trip to them (D119 as refined on 27.12.2026). Returns how the open period ends, or None
    when there is none."""
    if not may_be_responsible(actor_role) or not may_be_responsible(user_role):
        raise ResponsibilityNotAllowed(ResponsibilityProblem.ROLE)
    if trip_status in END_BY_TRIP_STATUS:
        raise ResponsibilityNotAllowed(ResponsibilityProblem.TRIP_ENDED)
    now = current(periods)
    if now is None:
        return None
    if now.user_id == user_id:
        raise ResponsibilityNotAllowed(ResponsibilityProblem.ALREADY_RESPONSIBLE)
    if now.user_id != actor_id and not takeover_confirmed:
        raise ResponsibilityNotAllowed(ResponsibilityProblem.TAKEN)
    return ResponsibilityEnd.TAKEN_OVER


def hand_back(
    periods: Sequence[ResponsibilityPeriod], *, actor_id: uuid.UUID, actor_role: Role
) -> ResponsibilityEnd:
    """The responsible person hands the trip back; an admin may do it for them. Another planner
    takes the trip over instead."""
    if not may_be_responsible(actor_role):
        raise ResponsibilityNotAllowed(ResponsibilityProblem.ROLE)
    now = current(periods)
    if now is None or (now.user_id != actor_id and actor_role is not Role.ADMIN):
        raise ResponsibilityNotAllowed(ResponsibilityProblem.NOT_RESPONSIBLE)
    return ResponsibilityEnd.HANDBACK


def end_with_trip(new_status: TripStatus) -> ResponsibilityEnd | None:
    """How a trip's new state ends the open period, or None when the period goes on."""
    return END_BY_TRIP_STATUS.get(new_status)


def is_on_someone_else(periods: Sequence[ResponsibilityPeriod], actor_id: uuid.UUID) -> bool:
    """A warning, not a block, when someone edits a trip another person is responsible for."""
    now = current(periods)
    return now is not None and now.user_id != actor_id

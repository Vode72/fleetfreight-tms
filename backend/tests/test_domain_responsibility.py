"""Who is responsible for a trip (D119)."""

import uuid
from datetime import UTC, datetime

import pytest

from domain.responsibility import (
    ResponsibilityEnd,
    ResponsibilityNotAllowed,
    ResponsibilityPeriod,
    ResponsibilityProblem,
    current,
    end_with_trip,
    hand_back,
    is_on_someone_else,
    take,
)
from domain.roles import Role
from domain.trip_states import TripStatus

ANN, BEN = uuid.uuid4(), uuid.uuid4()
START, END = datetime(2026, 12, 14, 8, tzinfo=UTC), datetime(2026, 12, 14, 9, tzinfo=UTC)
CLOSED = ResponsibilityPeriod(BEN, START, END)
ANNS = [CLOSED, ResponsibilityPeriod(ANN, END)]
P = ResponsibilityProblem


def _take(
    periods: list[ResponsibilityPeriod],
    user: uuid.UUID = BEN,
    status: TripStatus = TripStatus.PLANNED,
    actor: Role = Role.PLANNER,
    actor_id: uuid.UUID = BEN,
    role: Role = Role.PLANNER,
    confirmed: bool = False,
) -> ResponsibilityEnd | None:
    return take(
        status,
        periods,
        actor_id=actor_id,
        actor_role=actor,
        user_id=user,
        user_role=role,
        takeover_confirmed=confirmed,
    )


def test_a_free_trip_is_taken_and_a_taken_one_after_a_confirmation() -> None:
    assert _take([CLOSED]) is None
    assert _take(ANNS, confirmed=True) is ResponsibilityEnd.TAKEN_OVER
    for problem, kw in (
        (P.TAKEN, {}),
        (P.ALREADY_RESPONSIBLE, {"user": ANN, "confirmed": True}),
        (P.ROLE, {"actor": Role.VIEWER}),
        (P.ROLE, {"role": Role.VIEWER}),
        (P.TRIP_ENDED, {"status": TripStatus.CLOSED}),
        (P.TRIP_ENDED, {"status": TripStatus.CANCELLED}),
    ):
        with pytest.raises(ResponsibilityNotAllowed) as error:
            _take(ANNS, **kw)
        assert error.value.problem is problem


def test_any_planner_gives_a_trip_to_another() -> None:
    # Ann gives her own trip to Ben; Ben, who is not responsible, must confirm giving Ann's on
    assert _take(ANNS, actor_id=ANN) is ResponsibilityEnd.TAKEN_OVER
    assert _take([CLOSED], user=ANN) is None
    carl = uuid.uuid4()
    with pytest.raises(ResponsibilityNotAllowed) as error:
        _take(ANNS, user=carl)
    assert error.value.problem is P.TAKEN
    assert _take(ANNS, user=carl, confirmed=True) is ResponsibilityEnd.TAKEN_OVER


def test_the_responsible_person_or_an_admin_hands_back() -> None:
    assert hand_back(ANNS, actor_id=ANN, actor_role=Role.PLANNER) is ResponsibilityEnd.HANDBACK
    assert hand_back(ANNS, actor_id=BEN, actor_role=Role.ADMIN) is ResponsibilityEnd.HANDBACK
    for periods, role in ((ANNS, Role.PLANNER), ([CLOSED], Role.ADMIN), (ANNS, Role.VIEWER)):
        with pytest.raises(ResponsibilityNotAllowed):
            hand_back(periods, actor_id=BEN, actor_role=role)


def test_the_trips_end_ends_the_period_and_others_get_a_warning() -> None:
    assert end_with_trip(TripStatus.CLOSED) is ResponsibilityEnd.TRIP_CLOSED
    assert end_with_trip(TripStatus.CANCELLED) is ResponsibilityEnd.TRIP_CANCELLED
    assert end_with_trip(TripStatus.IN_PROGRESS) is None
    assert is_on_someone_else(ANNS, BEN) and not is_on_someone_else(ANNS, ANN)
    assert not is_on_someone_else([CLOSED], ANN)
    with pytest.raises(ValueError, match="at most one"):
        current([*ANNS, ResponsibilityPeriod(BEN, END)])

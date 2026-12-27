"""Booked slots at a Node, judged with the order's delivery time (D82, D120)."""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from domain.appointments import (
    Appointment,
    AppointmentNotAllowed,
    AppointmentProblem,
    AppointmentStatus,
    BookingCheck,
    BookingReason,
    ForbiddenAppointmentTransition,
    Slot,
    SlotProblem,
    check_booking,
    check_delivery_time,
    combined_level,
    ensure_can_add,
    handling_start,
    in_force,
    slot_problem,
    transition,
)
from domain.time_types import CheckLevel, DeliveryTime, TimeBound, TimeCheckReason

BERLIN = ZoneInfo("Europe/Berlin")
DAY = date(2026, 12, 14)
S = AppointmentStatus
L = CheckLevel


def _at(hour: int, minute: int = 0, day: int = 14) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=BERLIN)


SLOT = Slot(_at(10), _at(11))
NOW = _at(8, day=10)


def _termin(hour: int) -> DeliveryTime:
    return DeliveryTime.termin(TimeBound(DAY, time(8)), TimeBound(DAY, time(hour)))


def test_the_states_of_a_booking() -> None:
    allowed = {(S.REQUESTED, S.BOOKED), (S.REQUESTED, S.CANCELLED), (S.BOOKED, S.CANCELLED)}
    for current in S:
        for target in S:
            if (current, target) in allowed:
                assert transition(current, target) is target
            else:
                with pytest.raises(ForbiddenAppointmentTransition):
                    transition(current, target)
    with pytest.raises(ValueError):
        Slot(_at(11), _at(10))
    with pytest.raises(ValueError):
        Slot(datetime(2026, 12, 14, 10), _at(11))


def test_a_moved_booking_stays_until_the_new_one_is_confirmed() -> None:
    old = Appointment(uuid.uuid4(), S.BOOKED)
    gone = Appointment(uuid.uuid4(), S.CANCELLED)
    ensure_can_add([], None)
    ensure_can_add([old, gone], old.id)
    ensure_can_add([gone], gone.id)
    wish = Appointment(uuid.uuid4(), S.REQUESTED, replaces_id=old.id)
    assert in_force([gone, wish, old]) is old
    assert in_force([gone, wish]) is None
    P = AppointmentProblem
    for rows, replaces, problem in (
        ([old], None, P.BOOKING_IN_FORCE),
        ([old, gone], gone.id, P.BOOKING_IN_FORCE),
        ([old, wish], old.id, P.REQUEST_OPEN),
        ([gone], uuid.uuid4(), P.REPLACES_UNKNOWN),
    ):
        with pytest.raises(AppointmentNotAllowed) as error:
            ensure_can_add(rows, replaces)
        assert error.value.problem is problem
    # booked at once: the old one is cancelled first
    with pytest.raises(AppointmentNotAllowed):
        ensure_can_add([old], old.id, S.BOOKED)
    ensure_can_add([gone], gone.id, S.BOOKED)


def _booking(
    booked: Slot | None, arrival: datetime | None, required: bool = True, now: datetime = NOW
) -> BookingCheck | None:
    return check_booking(booking_required=required, booked=booked, arrival=arrival, now=now)


def test_a_needed_booking_that_is_missing() -> None:
    assert _booking(None, _at(9), required=False) is None
    assert _booking(None, None) == BookingCheck(
        L.OPEN, BookingReason.BOOKING_MISSING, mandatory=False
    )
    assert _booking(None, _at(9), now=_at(9, day=13)) == BookingCheck(
        L.OPEN, BookingReason.BOOKING_MISSING, mandatory=False
    )
    assert _booking(None, _at(9), now=_at(9, 1, day=13)) == BookingCheck(
        L.RISK, BookingReason.BOOKING_MISSING_SOON
    )


@pytest.mark.parametrize("required", [True, False])
def test_early_waits_and_late_is_a_risk(required: bool) -> None:
    early = _booking(SLOT, _at(8, 30), required)
    assert early == BookingCheck(L.OK, BookingReason.WAITS_FOR_SLOT, timedelta(minutes=90))
    assert _booking(SLOT, _at(10, 30), required) == BookingCheck(L.OK, BookingReason.BOOKED)
    assert _booking(SLOT, _at(11), required) == BookingCheck(L.OK, BookingReason.BOOKED)
    late = _booking(SLOT, _at(11, 1), required)
    assert late == BookingCheck(L.RISK, BookingReason.AFTER_SLOT)


def test_the_delivery_time_is_compared_with_the_booked_start() -> None:
    # by itself the arrival is in good time, but unloading starts only at 10
    assert check_delivery_time(_termin(10), _at(8), BERLIN, None).level is L.OK
    tight = check_delivery_time(_termin(10), _at(8), BERLIN, SLOT)
    assert (tight.level, tight.reason) == (L.RISK, TimeCheckReason.WITHIN_MARGIN)
    assert tight.wait == timedelta(hours=2)
    late = check_delivery_time(
        _termin(11), _at(8), BERLIN, SLOT, handling_duration=timedelta(minutes=90)
    )
    assert (late.level, late.reason) == (L.RISK, TimeCheckReason.LATE)
    # a planned handling after the slot's start still counts
    assert handling_start(_at(8), SLOT, _at(10, 30)) == _at(10, 30)
    assert handling_start(_at(8), None) == _at(8)
    assert handling_start(_at(8).astimezone(UTC), SLOT) == _at(10)


def test_handling_is_not_planned_before_the_arrival() -> None:
    for booked in (None, SLOT):
        with pytest.raises(ValueError):
            check_delivery_time(_termin(11), _at(9), BERLIN, booked, planned_handling=_at(8))


def test_fix_keeps_its_day_whatever_is_booked() -> None:
    fix = DeliveryTime.fix(DAY, time(10), time(12))
    assert check_delivery_time(fix, _at(8), BERLIN, SLOT).level is L.OK
    # arriving the evening before is blocked although the slot is on the FIX day (Toni 25.12.2026)
    before = check_delivery_time(fix, _at(20, day=13), BERLIN, SLOT)
    assert (before.level, before.reason) == (L.BLOCKED, TimeCheckReason.WRONG_DAY)
    # booked on the next day: the plan is on a wrong day
    moved = Slot(_at(10, day=15), _at(11, day=15))
    assert check_delivery_time(fix, _at(8), BERLIN, moved).level is L.BLOCKED
    # booked after the FIX time on its day
    assert check_delivery_time(fix, _at(8), BERLIN, Slot(_at(13), _at(14))).level is L.RISK
    # a slot before the FIX time: handling still waits for the FIX time
    early = check_delivery_time(fix, _at(8), BERLIN, Slot(_at(9), _at(12)))
    assert early.level is L.OK and early.handling_start == _at(10)
    inside = check_delivery_time(fix, _at(9, 30), BERLIN, Slot(_at(9), _at(12)))
    assert inside.handling_start == _at(10)


def test_the_stricter_result_wins() -> None:
    missing = check_booking(booking_required=True, booked=None, arrival=None, now=_at(8))
    assert missing is not None and missing.level is L.OPEN and not missing.mandatory
    late = BookingCheck(L.RISK, BookingReason.AFTER_SLOT)
    wrong_day = check_delivery_time(DeliveryTime.fix(DAY), _at(8, day=15), BERLIN, None)
    agreed_later = check_delivery_time(
        DeliveryTime.to_be_agreed(TimeBound(DAY), TimeBound(DAY)), _at(8), BERLIN, None
    )
    assert combined_level(late, wrong_day) is L.BLOCKED
    assert combined_level(missing, wrong_day) is L.BLOCKED
    # a time still to be agreed is a note, it does not hide the risk
    assert combined_level(late, agreed_later) is L.RISK
    # nor does a missing booking set the level (Toni 27.12.2026)
    assert combined_level(missing, None) is L.OK
    delivery_late = check_delivery_time(_termin(8), _at(9), BERLIN, None)
    assert combined_level(missing, delivery_late) is L.RISK
    assert combined_level(None, None) is L.OK


def test_a_slot_that_does_not_suit_the_order() -> None:
    assert slot_problem(SLOT, _termin(11), BERLIN) is None
    assert slot_problem(SLOT, _termin(10), BERLIN) is SlotProblem.ENDS_AFTER_DEADLINE
    assert slot_problem(SLOT, DeliveryTime.fix(DAY), BERLIN) is None
    assert slot_problem(SLOT, DeliveryTime.fix(DAY, time(10)), BERLIN) is None
    assert slot_problem(SLOT, DeliveryTime.fix(DAY, time(10), time(12)), BERLIN) is None
    for fix in (
        DeliveryTime.fix(date(2026, 12, 15)),
        DeliveryTime.fix(DAY, time(10, 30)),
        DeliveryTime.fix(DAY, time(8), time(10, 30)),
    ):
        assert slot_problem(SLOT, fix, BERLIN) is SlotProblem.OUTSIDE_FIX_TIME
    eta = DeliveryTime.eta(TimeBound(DAY), TimeBound(DAY))
    assert slot_problem(Slot(_at(8, day=20), _at(9, day=20)), eta, BERLIN) is None

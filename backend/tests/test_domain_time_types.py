from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from domain.time_types import (
    DEFAULT_MARGIN,
    PRIORITY,
    CheckLevel,
    DeliveryTime,
    DeliveryTimeProblem,
    TimeBound,
    TimeCheckReason,
    TimeType,
    TimeWindow,
    delivery_precedes_pickup,
    delivery_time_problem,
    evaluate,
    priority,
    skipped_clock_times,
    validate_window_in_zone,
)

HEL = ZoneInfo("Europe/Helsinki")
BER = ZoneInfo("Europe/Berlin")
NOV20 = date(2026, 11, 20)


def at(hour: int, minute: int = 0, day: int = 20, tz: ZoneInfo = HEL, month: int = 11) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=tz)


def bound(hour: int, minute: int = 0, day: int = 20, month: int = 11) -> TimeBound:
    return TimeBound(date(2026, month, day), time(hour, minute))


def day_bound(day: int = 20, month: int = 11) -> TimeBound:
    return TimeBound(date(2026, month, day))


def termin_by(hour: int, minute: int = 0, day: int = 20, month: int = 11) -> DeliveryTime:
    """Termin with the recommended Earliest at the start of the same day."""
    return DeliveryTime.termin(day_bound(day, month), bound(hour, minute, day, month))


def eta(latest: TimeBound) -> DeliveryTime:
    return DeliveryTime.eta(TimeBound(latest.day), latest)


# The example of 4.12.2026: Termin 12.12., Earliest 08:00 (recommendation), Latest 14:00.
BY_16 = DeliveryTime.termin(bound(8), bound(16))
WINDOW = TimeWindow(bound(8), bound(16))


# --- priority -----------------------------------------------------------------------------


def test_priority_order_is_fix_termin_eta_to_be_agreed() -> None:
    assert PRIORITY == (TimeType.FIX, TimeType.TERMIN, TimeType.ETA, TimeType.TO_BE_AGREED)
    assert [priority(t) for t in PRIORITY] == [0, 1, 2, 3]


def test_priority_sorts_most_binding_first() -> None:
    mixed = [TimeType.TO_BE_AGREED, TimeType.ETA, TimeType.FIX, TimeType.TERMIN]
    assert sorted(mixed, key=priority) == list(PRIORITY)


def test_default_margin_is_30_minutes() -> None:
    assert timedelta(minutes=30) == DEFAULT_MARGIN


# --- window (pickup and delivery) ---------------------------------------------------------


def test_window_needs_both_bounds_in_order() -> None:
    window = TimeWindow(day_bound(), bound(16, day=21))
    assert (window.earliest, window.latest) == (day_bound(), bound(16, day=21))
    assert TimeWindow(bound(14), bound(14)).latest == bound(14)
    assert TimeWindow(day_bound(), day_bound()).earliest == day_bound()


@pytest.mark.parametrize(
    ("earliest", "latest"),
    [
        (bound(16), bound(14)),
        (bound(14, day=21), bound(16, day=20)),
        (day_bound(21), day_bound(20)),
    ],
)
def test_window_latest_before_earliest_is_rejected(earliest: TimeBound, latest: TimeBound) -> None:
    with pytest.raises(ValueError, match="before Earliest"):
        TimeWindow(earliest, latest)


def test_bound_clock_time_must_be_local() -> None:
    with pytest.raises(ValueError, match="local"):
        TimeBound(NOV20, time(14, tzinfo=HEL))


# --- structure of the delivery time -------------------------------------------------------


def test_fix_constructors_give_day_exact_time_and_range() -> None:
    assert DeliveryTime.fix(NOV20).window == TimeWindow(day_bound(), day_bound())
    assert DeliveryTime.fix(NOV20, time(10)).window == TimeWindow(bound(10), bound(10))
    assert DeliveryTime.fix(NOV20, time(10), time(12)).window == TimeWindow(bound(10), bound(12))
    with pytest.raises(ValueError, match="needs a start"):
        DeliveryTime.fix(NOV20, end=time(12))


@pytest.mark.parametrize(
    ("time_type", "earliest", "latest"),
    [
        (TimeType.FIX, day_bound(20), day_bound(21)),  # FIX is one day
        (TimeType.FIX, bound(10), bound(10, day=21)),
        (TimeType.FIX, day_bound(), bound(12)),  # whole day or clock times, not mixed
        (TimeType.FIX, bound(10), day_bound()),
        (TimeType.TERMIN, bound(8), day_bound()),  # the deadline has a clock time
    ],
)
def test_invalid_structures_are_rejected(
    time_type: TimeType, earliest: TimeBound, latest: TimeBound
) -> None:
    with pytest.raises(ValueError):
        DeliveryTime(time_type, TimeWindow(earliest, latest))


@pytest.mark.parametrize("time_type", [TimeType.ETA, TimeType.TO_BE_AGREED])
def test_eta_and_to_be_agreed_take_any_window(time_type: TimeType) -> None:
    assert DeliveryTime(time_type, WINDOW).window == WINDOW
    assert DeliveryTime(time_type, TimeWindow(day_bound(), day_bound(22))).time_type is time_type


def test_termin_needs_no_clock_time_on_the_recommended_earliest() -> None:
    assert termin_by(16).window == TimeWindow(day_bound(), bound(16))


def test_naive_and_invalid_inputs_are_rejected() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate(DeliveryTime.fix(NOV20), datetime(2026, 11, 20, 9), HEL)
    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate(DeliveryTime.fix(NOV20), at(9), HEL, planned_handling=datetime(2026, 11, 20, 9))
    with pytest.raises(ValueError, match="margin"):
        evaluate(BY_16, at(9), HEL, margin=timedelta(minutes=-1))
    with pytest.raises(ValueError, match="handling_duration"):
        evaluate(BY_16, at(9), HEL, handling_duration=timedelta(minutes=-1))
    with pytest.raises(ValueError, match="before arrival"):
        evaluate(BY_16, at(14), HEL, planned_handling=at(13))


# --- FIX day: another day is wrong data (BLOCKED) -----------------------------------------


@pytest.mark.parametrize("hour", [0, 7, 15, 23])
def test_fix_day_is_ok_at_any_hour(hour: int) -> None:
    result = evaluate(DeliveryTime.fix(NOV20), at(hour), HEL)
    assert result.level is CheckLevel.OK
    assert result.reason is TimeCheckReason.ON_TIME
    assert result.mandatory


def test_fix_arriving_the_day_before_blocks() -> None:
    # The vehicle goes to a FIX unloading on the FIX day; arriving the day before is a wrong plan.
    result = evaluate(DeliveryTime.fix(NOV20), at(21, day=19), HEL)
    assert (result.level, result.reason) == (CheckLevel.BLOCKED, TimeCheckReason.WRONG_DAY)
    assert result.handling_start == at(0)
    assert result.wait == timedelta(hours=3)


def test_fix_example_arriving_a_day_early_blocks_and_shows_the_wait() -> None:
    # FIX 12.12. 10:00-14:00, vehicle on site 11.12. at 10:00: a wrong plan, 24 h of waiting
    # that is not charged to the customer (D82).
    fix_10_14 = DeliveryTime.fix(date(2026, 12, 12), time(10), time(14))
    result = evaluate(fix_10_14, at(10, day=11, month=12), HEL)
    assert (result.level, result.reason) == (CheckLevel.BLOCKED, TimeCheckReason.WRONG_DAY)
    assert result.wait == timedelta(hours=24)
    assert result.handling_start == at(10, day=12, month=12)


def test_fix_arriving_the_day_before_blocks_even_if_handling_is_on_the_day() -> None:
    fix_10 = DeliveryTime.fix(NOV20, time(10))
    result = evaluate(fix_10, at(18, day=19), HEL, planned_handling=at(10))
    assert (result.level, result.reason) == (CheckLevel.BLOCKED, TimeCheckReason.WRONG_DAY)


def test_fix_arriving_at_midnight_of_the_day_is_ok() -> None:
    result = evaluate(DeliveryTime.fix(NOV20, time(10)), at(0), HEL)
    assert (result.level, result.reason, result.wait) == (
        CheckLevel.OK,
        TimeCheckReason.WAITS,
        timedelta(hours=10),
    )


def test_fix_unloading_planned_the_day_before_blocks() -> None:
    result = evaluate(DeliveryTime.fix(NOV20), at(21, day=19), HEL, planned_handling=at(22, day=19))
    assert result.level is CheckLevel.BLOCKED
    assert result.reason is TimeCheckReason.WRONG_DAY
    assert result.handling_start == at(22, day=19)


def test_fix_after_the_day_blocks() -> None:
    result = evaluate(DeliveryTime.fix(NOV20), at(0, 1, day=21), HEL)
    assert result.level is CheckLevel.BLOCKED
    assert result.reason is TimeCheckReason.WRONG_DAY
    assert result.slack is None


def test_fix_has_no_margin() -> None:
    result = evaluate(DeliveryTime.fix(NOV20), at(23, 59), HEL, margin=timedelta(hours=5))
    assert result.level is CheckLevel.OK


def test_fix_uses_the_location_local_date() -> None:
    # 23:30 Berlin on the 20th is 00:30 on the 21st in Helsinki.
    planned = at(23, 30, day=20, tz=BER)
    assert evaluate(DeliveryTime.fix(NOV20), planned, BER).level is CheckLevel.OK
    assert evaluate(DeliveryTime.fix(NOV20), planned, HEL).level is CheckLevel.BLOCKED


@pytest.mark.parametrize(("day", "month"), [(25, 10), (29, 3)])  # 25-hour and 23-hour days
def test_fix_day_boundaries_on_dst_change_days(day: int, month: int) -> None:
    fix = DeliveryTime.fix(date(2026, month, day))
    assert evaluate(fix, at(0, day=day, month=month), HEL).level is CheckLevel.OK
    assert evaluate(fix, at(23, 59, day=day, month=month), HEL).level is CheckLevel.OK
    assert evaluate(fix, at(0, day=day + 1, month=month), HEL).level is CheckLevel.BLOCKED


# --- FIX exact time and range: late on the day is a RISK, another day BLOCKED -------------


def test_fix_exact_time_waits_for_it_and_is_a_risk_after_it() -> None:
    fix_10 = DeliveryTime.fix(NOV20, time(10))
    early = evaluate(fix_10, at(9), HEL)
    assert (early.level, early.reason, early.wait) == (
        CheckLevel.OK,
        TimeCheckReason.WAITS,
        timedelta(hours=1),
    )
    assert early.handling_start == at(10)
    assert evaluate(fix_10, at(10), HEL).level is CheckLevel.OK
    late = evaluate(fix_10, at(10, 5), HEL)
    assert (late.level, late.reason, late.slack) == (
        CheckLevel.RISK,
        TimeCheckReason.LATE,
        timedelta(minutes=-5),
    )
    assert late.mandatory


def test_fix_handling_planned_before_the_fixed_time_waits_for_it() -> None:
    # No separate check for a start before Earliest: the vehicle waits.
    result = evaluate(DeliveryTime.fix(NOV20, time(10)), at(9), HEL, planned_handling=at(9, 30))
    assert (result.level, result.reason, result.wait) == (
        CheckLevel.OK,
        TimeCheckReason.WAITS,
        timedelta(hours=1),
    )
    assert result.handling_start == at(10)


def test_fix_planned_handling_exactly_at_the_fixed_time_is_ok() -> None:
    result = evaluate(DeliveryTime.fix(NOV20, time(10)), at(9), HEL, planned_handling=at(10))
    assert (result.level, result.reason, result.wait) == (
        CheckLevel.OK,
        TimeCheckReason.WAITS,
        timedelta(hours=1),
    )


def test_fix_range_waits_for_its_start() -> None:
    fix_10_12 = DeliveryTime.fix(NOV20, time(10), time(12))
    result = evaluate(fix_10_12, at(9, 15), HEL)
    assert (result.level, result.reason, result.wait) == (
        CheckLevel.OK,
        TimeCheckReason.WAITS,
        timedelta(minutes=45),
    )
    assert result.handling_start == at(10)
    assert result.slack == timedelta(hours=2)


def test_fix_range_inside_is_ok_without_margin() -> None:
    fix_10_12 = DeliveryTime.fix(NOV20, time(10), time(12))
    result = evaluate(fix_10_12, at(11, 50), HEL, margin=timedelta(hours=1))
    assert (result.level, result.reason) == (CheckLevel.OK, TimeCheckReason.ON_TIME)
    assert evaluate(fix_10_12, at(12), HEL).level is CheckLevel.OK


def test_fix_range_counts_the_start_of_handling_not_its_end() -> None:
    fix_10_12 = DeliveryTime.fix(NOV20, time(10), time(12))
    result = evaluate(fix_10_12, at(11, 30), HEL, handling_duration=timedelta(hours=2))
    assert result.level is CheckLevel.OK


def test_fix_range_start_after_it_on_the_day_is_a_risk() -> None:
    fix_10_12 = DeliveryTime.fix(NOV20, time(10), time(12))
    late = evaluate(fix_10_12, at(12, 1), HEL)
    assert (late.level, late.reason) == (CheckLevel.RISK, TimeCheckReason.LATE)
    planned = evaluate(fix_10_12, at(11), HEL, planned_handling=at(12, 30))
    assert (planned.level, planned.reason) == (CheckLevel.RISK, TimeCheckReason.LATE)
    evening = evaluate(fix_10_12, at(23, 59), HEL)
    assert (evening.level, evening.reason) == (CheckLevel.RISK, TimeCheckReason.LATE)


def test_fix_range_handling_planned_before_it_waits() -> None:
    fix_10_12 = DeliveryTime.fix(NOV20, time(10), time(12))
    result = evaluate(fix_10_12, at(9), HEL, planned_handling=at(9, 45))
    assert (result.level, result.reason) == (CheckLevel.OK, TimeCheckReason.WAITS)
    assert result.handling_start == at(10)


@pytest.mark.parametrize("delivery", [DeliveryTime.fix(NOV20, time(10)), DeliveryTime.fix(NOV20)])
def test_fix_handling_on_another_day_blocks(delivery: DeliveryTime) -> None:
    next_day = evaluate(delivery, at(8, day=21), HEL)
    assert (next_day.level, next_day.reason) == (CheckLevel.BLOCKED, TimeCheckReason.WRONG_DAY)
    day_before = evaluate(delivery, at(8, day=19), HEL, planned_handling=at(11, day=19))
    assert (day_before.level, day_before.reason) == (
        CheckLevel.BLOCKED,
        TimeCheckReason.WRONG_DAY,
    )


def test_fix_example_10_to_12_on_12_december() -> None:
    # D82 refinement 5.12.2026: FIX 12.12. 10:00-12:00.
    fix_10_12 = DeliveryTime.fix(date(2026, 12, 12), time(10), time(12))

    def on(day: int, hour: int, minute: int = 0) -> datetime:
        return at(hour, minute, day=day, month=12)

    waits = evaluate(fix_10_12, on(12, 9, 30), HEL)
    assert (waits.level, waits.reason, waits.wait) == (
        CheckLevel.OK,
        TimeCheckReason.WAITS,
        timedelta(minutes=30),
    )
    assert waits.handling_start == on(12, 10)
    inside = evaluate(fix_10_12, on(12, 11), HEL)
    assert (inside.level, inside.reason) == (CheckLevel.OK, TimeCheckReason.ON_TIME)
    late = evaluate(fix_10_12, on(12, 12, 4), HEL)
    assert (late.level, late.reason, late.slack) == (
        CheckLevel.RISK,
        TimeCheckReason.LATE,
        timedelta(minutes=-4),
    )
    next_day = evaluate(fix_10_12, on(12, 18), HEL, planned_handling=on(13, 10))
    assert (next_day.level, next_day.reason) == (CheckLevel.BLOCKED, TimeCheckReason.WRONG_DAY)


def test_fix_unloading_day_moved_on_a_running_trip() -> None:
    # The customer moves the unloading of a running trip from 12.12. to 13.12. The trip's
    # unloading Node plans the handling (arrival 10:00, unloading 10:30).
    old = DeliveryTime.fix(date(2026, 12, 12), time(10), time(12))
    new = DeliveryTime.fix(date(2026, 12, 13), time(10), time(12))

    def check(delivery: DeliveryTime, day: int) -> tuple[CheckLevel, TimeCheckReason]:
        arrival, handling = at(10, day=day, month=12), at(10, 30, day=day, month=12)
        result = evaluate(delivery, arrival, HEL, planned_handling=handling)
        return (result.level, result.reason)

    assert check(old, 12) == (CheckLevel.OK, TimeCheckReason.WAITS)
    # The order's window is corrected to 13.12. but the trip still unloads on 12.12.
    assert check(new, 12) == (CheckLevel.BLOCKED, TimeCheckReason.WRONG_DAY)
    # The trip is moved to 13.12. but the order still says 12.12.
    assert check(old, 13) == (CheckLevel.BLOCKED, TimeCheckReason.WRONG_DAY)
    # The order's window and the trip both on 13.12.
    assert check(new, 13) == (CheckLevel.OK, TimeCheckReason.WAITS)


def test_fix_wait_is_real_elapsed_time_across_spring_dst_change() -> None:
    fix_10 = DeliveryTime.fix(date(2026, 3, 29), time(10))
    assert evaluate(fix_10, at(2, day=29, month=3), HEL).wait == timedelta(hours=7)


def test_fix_clock_time_skipped_by_spring_dst_change_is_rejected() -> None:
    gap = DeliveryTime.fix(date(2026, 3, 29), time(3, 30))
    with pytest.raises(ValueError, match="does not exist"):
        evaluate(gap, at(1, day=29, month=3), HEL)


# --- TERMIN: unloading by Latest, Earliest only a recommendation (D82 refinement) ---------


def test_termin_example_earliest_8_latest_14() -> None:
    # Termin 12.12., Earliest 08:00 (recommendation), Latest 14:00: unloading by 14:00.
    by_14 = DeliveryTime.termin(bound(8, day=12, month=12), bound(14, day=12, month=12))

    def on_12th(hour: int, minute: int = 0) -> datetime:
        return at(hour, minute, day=12, month=12)

    assert evaluate(by_14, on_12th(7), HEL).level is CheckLevel.OK
    assert evaluate(by_14, on_12th(12), HEL).level is CheckLevel.OK
    done_at_14 = evaluate(by_14, on_12th(13), HEL, handling_duration=timedelta(hours=1))
    assert (done_at_14.level, done_at_14.reason) == (
        CheckLevel.RISK,
        TimeCheckReason.WITHIN_MARGIN,
    )
    late = evaluate(by_14, on_12th(14, 10), HEL)
    assert (late.level, late.reason) == (CheckLevel.RISK, TimeCheckReason.LATE)


def test_termin_before_the_recommended_earliest_is_ok_and_nobody_waits() -> None:
    result = evaluate(BY_16, at(6), HEL)
    assert result.level is CheckLevel.OK
    assert result.reason is TimeCheckReason.ON_TIME
    assert result.mandatory
    assert result.wait is None
    assert result.handling_start == at(6)
    assert result.slack == timedelta(hours=10)


def test_termin_days_early_is_still_ok() -> None:
    assert evaluate(BY_16, at(8, day=17), HEL).level is CheckLevel.OK


def test_termin_late_is_a_risk_not_blocked() -> None:
    result = evaluate(BY_16, at(16, 5), HEL)
    assert result.level is CheckLevel.RISK
    assert result.reason is TimeCheckReason.LATE
    assert result.slack == timedelta(minutes=-5)
    assert result.mandatory


def test_termin_near_the_deadline_is_a_risk() -> None:
    result = evaluate(BY_16, at(15, 45), HEL)
    assert result.level is CheckLevel.RISK
    assert result.reason is TimeCheckReason.WITHIN_MARGIN
    assert result.slack == timedelta(minutes=15)


def test_termin_margin_boundary() -> None:
    assert evaluate(BY_16, at(15, 30), HEL).level is CheckLevel.OK
    almost = at(15, 30) + timedelta(seconds=1)
    assert evaluate(BY_16, almost, HEL).level is CheckLevel.RISK


def test_termin_exactly_at_the_deadline_is_within_margin_not_late() -> None:
    result = evaluate(BY_16, at(16), HEL)
    assert (result.level, result.reason, result.slack) == (
        CheckLevel.RISK,
        TimeCheckReason.WITHIN_MARGIN,
        timedelta(0),
    )
    assert evaluate(BY_16, at(16), HEL, margin=timedelta(0)).level is CheckLevel.OK


def test_termin_end_of_unloading_is_compared_when_duration_is_given() -> None:
    # Arrives 15:00, unloading takes 90 minutes and ends 16:30: after the deadline.
    result = evaluate(BY_16, at(15), HEL, handling_duration=timedelta(minutes=90))
    assert result.level is CheckLevel.RISK
    assert result.reason is TimeCheckReason.LATE
    assert result.slack == timedelta(minutes=-30)
    assert result.handling_start == at(15)
    assert evaluate(BY_16, at(15), HEL).level is CheckLevel.OK


def test_termin_margin_boundary_with_handling_duration() -> None:
    duration = timedelta(minutes=90)
    assert evaluate(BY_16, at(14), HEL, handling_duration=duration).level is CheckLevel.OK
    almost = at(14) + timedelta(seconds=1)
    result = evaluate(BY_16, almost, HEL, handling_duration=duration)
    assert (result.level, result.reason) == (CheckLevel.RISK, TimeCheckReason.WITHIN_MARGIN)


def test_termin_end_of_planned_handling_is_compared() -> None:
    result = evaluate(
        BY_16, at(12), HEL, planned_handling=at(14), handling_duration=timedelta(hours=1)
    )
    assert result.level is CheckLevel.OK
    assert result.reason is TimeCheckReason.WAITS
    assert result.wait == timedelta(hours=2)
    assert result.slack == timedelta(hours=1)


def test_termin_planned_handling_without_duration_compares_its_start() -> None:
    result = evaluate(BY_16, at(12), HEL, planned_handling=at(15, 40))
    assert (result.level, result.reason, result.slack) == (
        CheckLevel.RISK,
        TimeCheckReason.WITHIN_MARGIN,
        timedelta(minutes=20),
    )


def test_late_planned_handling_is_a_risk_even_when_arrival_is_in_time() -> None:
    result = evaluate(BY_16, at(15), HEL, planned_handling=at(16, 10))
    assert (result.level, result.reason) == (CheckLevel.RISK, TimeCheckReason.LATE)


def test_margin_is_a_parameter() -> None:
    by_14 = termin_by(14)
    assert evaluate(by_14, at(13), HEL, margin=timedelta(hours=2)).level is CheckLevel.RISK
    assert evaluate(by_14, at(13, 59), HEL, margin=timedelta(0)).level is CheckLevel.OK


def test_termin_is_local_to_the_location() -> None:
    # 16:00 at a Berlin location is 17:00 in Helsinki; 15:30 Helsinki time is 14:30 in Berlin.
    result = evaluate(BY_16, at(15, 30), BER)
    assert result.level is CheckLevel.OK
    assert result.slack == timedelta(minutes=90)


def test_slack_is_real_elapsed_time_across_autumn_dst_change() -> None:
    # Helsinki clocks go back 04:00 -> 03:00 on 25.10.2026: 02:00 to 10:00 is 9 real hours.
    by_10 = termin_by(10, day=25, month=10)
    assert evaluate(by_10, at(2, day=25, month=10), HEL).slack == timedelta(hours=9)


def test_slack_is_real_elapsed_time_across_spring_dst_change() -> None:
    # Helsinki clocks go forward 03:00 -> 04:00 on 29.3.2026: 02:00 to 10:00 is 7 real hours.
    by_10 = termin_by(10, day=29, month=3)
    assert evaluate(by_10, at(2, day=29, month=3), HEL).slack == timedelta(hours=7)


def test_clock_time_skipped_by_spring_dst_change_is_rejected() -> None:
    # Helsinki 29.3.2026: clocks go 03:00 -> 04:00, so 03:30 does not exist.
    gap = termin_by(3, 30, day=29, month=3)
    with pytest.raises(ValueError, match="does not exist"):
        evaluate(gap, at(1, day=29, month=3), HEL)


def test_repeated_clock_time_means_its_first_occurrence() -> None:
    # Helsinki 25.10.2026: 03:30 happens twice; the deadline 03:30 is the first (EEST) one.
    by_0330 = termin_by(3, 30, day=25, month=10)
    second = at(3, 30, day=25, month=10).replace(fold=1)
    result = evaluate(by_0330, second, HEL)
    assert (result.level, result.reason) == (CheckLevel.RISK, TimeCheckReason.LATE)


# --- ETA ----------------------------------------------------------------------------------


def test_eta_same_or_earlier_day_is_ok() -> None:
    eta_20 = eta(day_bound())
    assert evaluate(eta_20, at(23, 59), HEL).level is CheckLevel.OK
    earlier = evaluate(eta_20, at(10, day=19), HEL)
    assert earlier.level is CheckLevel.OK
    assert earlier.wait is None
    assert not earlier.mandatory


def test_eta_later_day_is_only_a_risk() -> None:
    result = evaluate(eta(day_bound()), at(0, 30, day=21), HEL)
    assert result.level is CheckLevel.RISK
    assert result.reason is TimeCheckReason.AFTER_ETA
    assert not result.mandatory


def test_eta_with_clock_time_has_no_margin() -> None:
    eta_10 = eta(bound(10))
    assert evaluate(eta_10, at(9, 59), HEL, margin=timedelta(hours=2)).level is CheckLevel.OK
    after = evaluate(eta_10, at(10, 1), HEL)
    assert (after.level, after.reason, after.slack) == (
        CheckLevel.RISK,
        TimeCheckReason.AFTER_ETA,
        timedelta(minutes=-1),
    )


def test_eta_does_not_wait_for_the_recommended_earliest() -> None:
    result = evaluate(DeliveryTime.eta(bound(10), bound(16)), at(7), HEL)
    assert (result.level, result.wait) == (CheckLevel.OK, None)


def test_eta_uses_the_location_local_date() -> None:
    planned = at(23, 30, day=20, tz=BER)  # 00:30 on the 21st in Helsinki
    assert evaluate(eta(day_bound()), planned, BER).level is CheckLevel.OK
    assert evaluate(eta(day_bound()), planned, HEL).level is CheckLevel.RISK


def test_eta_is_judged_on_the_planned_handling_day() -> None:
    result = evaluate(eta(day_bound()), at(22), HEL, planned_handling=at(7, day=21))
    assert result.level is CheckLevel.RISK
    assert result.reason is TimeCheckReason.AFTER_ETA
    assert result.wait == timedelta(hours=9)


# --- TO_BE_AGREED -------------------------------------------------------------------------


def test_to_be_agreed_is_a_non_mandatory_open() -> None:
    result = evaluate(DeliveryTime.to_be_agreed(bound(8), bound(16)), at(10), HEL)
    assert result.level is CheckLevel.OPEN
    assert result.reason is TimeCheckReason.TIME_TO_BE_AGREED
    assert not result.mandatory
    assert (result.handling_start, result.wait, result.slack) == (None, None, None)


# --- handling duration only matters for TERMIN --------------------------------------------


@pytest.mark.parametrize(
    "delivery",
    [
        DeliveryTime.fix(NOV20),
        DeliveryTime.fix(NOV20, time(10)),
        DeliveryTime.fix(NOV20, time(10), time(12)),
        eta(bound(10)),
    ],
)
def test_handling_duration_only_affects_termin(delivery: DeliveryTime) -> None:
    arrival = at(9, 50)
    without = evaluate(delivery, arrival, HEL)
    with_duration = evaluate(delivery, arrival, HEL, handling_duration=timedelta(hours=3))
    assert with_duration == without


# --- saving an order (2C-1a): structure problems and skipped clock times --------------------


def test_delivery_time_problems_match_the_constructor_errors() -> None:
    day, other = day_bound(12, 12), day_bound(13, 12)
    timed = bound(10, 0, 12, 12)
    assert delivery_time_problem(TimeType.FIX, day, other) is DeliveryTimeProblem.FIX_DAYS_DIFFER
    assert (
        delivery_time_problem(TimeType.FIX, timed, day_bound(12, 12))
        is DeliveryTimeProblem.FIX_CLOCK_TIME_MISMATCH
    )
    assert (
        delivery_time_problem(TimeType.TERMIN, day, day_bound(12, 12))
        is DeliveryTimeProblem.TERMIN_NEEDS_CLOCK_TIME
    )
    assert delivery_time_problem(TimeType.FIX, day, day) is None
    assert delivery_time_problem(TimeType.FIX, timed, timed) is None
    assert delivery_time_problem(TimeType.TERMIN, day, timed) is None
    assert delivery_time_problem(TimeType.ETA, day, other) is None
    assert delivery_time_problem(TimeType.TO_BE_AGREED, day, other) is None
    with pytest.raises(ValueError, match="same date"):
        DeliveryTime(TimeType.FIX, TimeWindow(day, other))


def test_skipped_clock_times_in_the_places_zone() -> None:
    gap = TimeBound(date(2026, 3, 29), time(3, 30))
    window = TimeWindow(gap, TimeBound(date(2026, 3, 29), time(5)))
    assert skipped_clock_times(window, HEL) == (gap,)
    assert skipped_clock_times(window, BER) == ()  # Berlin skips 02:00-03:00 instead
    assert skipped_clock_times(window, ZoneInfo("UTC")) == ()
    with pytest.raises(ValueError, match="does not exist"):
        validate_window_in_zone(window, HEL)
    validate_window_in_zone(window, BER)


def test_a_date_only_bound_and_a_repeated_time_are_never_skipped() -> None:
    date_only = TimeWindow(TimeBound(date(2026, 3, 29)), TimeBound(date(2026, 3, 29)))
    assert skipped_clock_times(date_only, HEL) == ()
    repeated = TimeWindow(
        TimeBound(date(2026, 10, 25), time(3, 30)), TimeBound(date(2026, 10, 25), time(4))
    )
    assert skipped_clock_times(repeated, HEL) == ()


def test_delivery_precedes_pickup_reads_each_window_in_its_own_zone() -> None:
    pickup = TimeWindow(bound(9, 0, 11, 12), bound(12, 0, 11, 12))  # Helsinki 09:00 = 07:00 UTC
    late_enough = TimeWindow(bound(7, 0, 11, 12), bound(8, 30, 11, 12))  # Berlin 08:30 = 07:30 UTC
    too_early = TimeWindow(bound(7, 0, 11, 12), bound(7, 30, 11, 12))  # Berlin 07:30 = 06:30 UTC
    assert not delivery_precedes_pickup(pickup, late_enough, pickup_tz=HEL, delivery_tz=BER)
    assert delivery_precedes_pickup(pickup, too_early, pickup_tz=HEL, delivery_tz=BER)
    # Read in one zone, the later of the two would look early too: Helsinki 08:30 < 09:00.
    assert delivery_precedes_pickup(pickup, late_enough, pickup_tz=HEL, delivery_tz=HEL)


def test_delivery_on_the_pickup_day_does_not_precede_it() -> None:
    day = TimeWindow(day_bound(11, 12), day_bound(11, 12))
    assert not delivery_precedes_pickup(day, day, pickup_tz=HEL, delivery_tz=BER)
    # Pickup the next whole day: the delivery day is over before the pickup begins.
    next_day = TimeWindow(day_bound(12, 12), day_bound(12, 12))
    assert delivery_precedes_pickup(next_day, day, pickup_tz=HEL, delivery_tz=HEL)
    # A delivery that ends at a clock time exactly when the pickup starts touches it: fine.
    pickup = TimeWindow(bound(10, 0, 11, 12), bound(12, 0, 11, 12))
    touching = TimeWindow(bound(8, 0, 11, 12), bound(10, 0, 11, 12))
    assert not delivery_precedes_pickup(pickup, touching, pickup_tz=HEL, delivery_tz=HEL)

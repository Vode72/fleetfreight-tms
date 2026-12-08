"""Order times: Earliest/Latest windows and the delivery time type (D80, D82). Pure domain module.

An order has an Earliest and a Latest separately for pickup and for delivery (`TimeWindow`).
Both bounds are required when the order is opened. A bound is a date with an optional clock time,
in the location's local time (as the customer states it).

Pickup has no time type: its window is a recommendation for planning, suggestions and
optimisation and gives no Plan Check result. Delivery has a time type, chosen from a list (the
customer may have a default), that says which bounds of the delivery window bind
(`DeliveryTime`, D80 as refined on 4.12.2026). There is no separate time field: the window holds
the time.

| Time type    | Earliest       | Latest                       | Example                     |
|--------------|----------------|------------------------------|-----------------------------|
| FIX          | binding        | binding                      | 12.12., 12.12. 10:00 or     |
|              |                |                              | 12.12. 10:00-12:00          |
| TERMIN       | recommendation | binding deadline, clock time | 12.12. 08:00-14:00, by 14   |
| ETA          | recommendation | estimate, not binding        | 12.12.                      |
| TO_BE_AGREED | recommendation | recommendation               | agreed with the receiver    |

FIX is one day: Earliest and Latest are on the same date, either both dates only (the whole day)
or both with a clock time (an exact time when equal, else a time range).

Plan Check (D77), through `evaluate`:
- FIX (D82 refinement, 5.12.2026): the day is what binds; the customer pays extra for a fixed
  unloading and the vehicle goes there for the FIX time. Arriving before Earliest on the FIX day
  is OK: the vehicle waits and handling starts at Earliest at the soonest, so there is no
  separate check for a start before Earliest. Handling starting after Latest on the FIX day is
  late, a RISK, and the dispatcher decides what to do (rule 8). An arrival or a handling planned
  on another day than the FIX day, before or after it, is BLOCKED: the trip or the order is
  wrong and must be corrected before Fix (e.g. the customer moved the unloading of a running
  trip: correct the order's delivery window and replan). The
  start of handling is what counts, also for a time range. No margin; the clock time is checked
  against the location's opening hours separately.
- TERMIN: Latest is a deadline ("by"), not a booking (D82 refinement), and Earliest only a
  recommendation. Arriving earlier is always OK and nobody waits for Earliest. When a handling
  duration is given, the end of unloading is compared with the deadline, otherwise the start of
  handling (by default the arrival). After the deadline is a RISK; within the margin before it is
  a RISK.
- ETA: not binding. Handling after Latest is a RISK; no margin.
- TO_BE_AGREED: a non-mandatory OPEN; the trip can be planned and confirmed, and the time is
  agreed with the receiver later.

FIX and TERMIN are mandatory checks, ETA and TO_BE_AGREED are not (D77).

A date-only time starts at 00:00 local time and lasts to the end of that day. A clock time
skipped by a daylight saving change is rejected; a repeated one means its first occurrence.

Priority, most binding first, used for conflicts, ordering and optimisation: FIX, TERMIN, ETA,
TO_BE_AGREED.

The margin is a setting (default 30 minutes, D80); the caller passes it in.

A booked time slot at the Node (D120) is checked separately; this module only judges the
order's delivery time.

Limitation: a date-only time assumes that local midnight exists. European zones change the
clocks at night but not at midnight; a zone whose change falls at 00:00 would be rejected.

Instants are compared in UTC: Python compares two datetimes that share one tzinfo by wall
clock, which is off by an hour across a daylight saving change.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo


class TimeType(StrEnum):
    """Delivery time type (D80). Pickup has no time type."""

    FIX = "FIX"
    TERMIN = "TERMIN"
    ETA = "ETA"
    TO_BE_AGREED = "TO_BE_AGREED"


# Most binding first (D80).
PRIORITY: tuple[TimeType, ...] = (
    TimeType.FIX,
    TimeType.TERMIN,
    TimeType.ETA,
    TimeType.TO_BE_AGREED,
)

DEFAULT_MARGIN = timedelta(minutes=30)


def priority(time_type: TimeType) -> int:
    """Rank of a time type: 0 is the most binding. Use as a sort key."""
    return PRIORITY.index(time_type)


class CheckLevel(StrEnum):
    """Plan Check levels (D77)."""

    OK = "OK"
    RISK = "RISK"
    OPEN = "OPEN"
    BLOCKED = "BLOCKED"


class TimeCheckReason(StrEnum):
    ON_TIME = "on_time"
    WAITS = "waits"  # handling starts after arrival: FIX waits for its time, or a later plan
    WRONG_DAY = "wrong_day"  # FIX: handling planned on another day; the data must be corrected
    WITHIN_MARGIN = "within_margin"  # TERMIN: less than the margin left before the deadline
    LATE = "late"  # FIX on its day or TERMIN: after the fixed time or the deadline
    AFTER_ETA = "after_eta"
    TIME_TO_BE_AGREED = "time_to_be_agreed"


def _require_aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


def _local_instant(day: date, at: time, tz: ZoneInfo) -> datetime:
    """A local wall-clock time at a location as an instant.

    A time skipped by a daylight saving change (e.g. 03:30 when clocks go 03:00 -> 04:00) does
    not exist and is rejected. A repeated time (clocks go back) means its first occurrence.
    """
    local = datetime.combine(day, at, tzinfo=tz)  # fold=0: first occurrence
    if _utc(local).astimezone(tz).replace(tzinfo=None) != local.replace(tzinfo=None):
        raise ValueError(f"{day} {at} does not exist in {tz.key} (daylight saving change)")
    return local


@dataclass(frozen=True)
class TimeBound:
    """A date with an optional clock time, in the location's local time."""

    day: date
    at: time | None = None

    def __post_init__(self) -> None:
        if self.at is not None and self.at.tzinfo is not None:
            raise ValueError("a bound's clock time is local: give it without a time zone")

    def sort_key(self, end_of_day: bool) -> tuple[date, time]:
        if self.at is not None:
            return (self.day, self.at)
        return (self.day, time.max if end_of_day else time.min)

    def start_instant(self, tz: ZoneInfo) -> datetime:
        """First instant of this time: the clock time, or 00:00 for a date only."""
        return _local_instant(self.day, self.at or time.min, tz)

    def end_instant(self, tz: ZoneInfo) -> datetime:
        """End of this time: the clock time, or (exclusive) midnight after a date only."""
        if self.at is not None:
            return _local_instant(self.day, self.at, tz)
        return _local_instant(self.day + timedelta(days=1), time.min, tz)


@dataclass(frozen=True)
class TimeWindow:
    """Earliest and Latest for pickup or delivery (D80). Both are required.

    On its own (pickup, or the recommended bounds of a delivery) a recommendation for planning,
    suggestions and optimisation; the delivery time type says which bounds bind.
    """

    earliest: TimeBound
    latest: TimeBound

    def __post_init__(self) -> None:
        if self.latest.sort_key(end_of_day=True) < self.earliest.sort_key(end_of_day=False):
            raise ValueError("Latest must not be before Earliest")


class DeliveryTimeProblem(StrEnum):
    """Structural rules of a delivery window for its time type (D80, D82).

    The database CHECK constraints of `orders` follow the same rules; the order validation turns
    each problem into a finding with a stable code.
    """

    FIX_DAYS_DIFFER = "fix_days_differ"
    FIX_CLOCK_TIME_MISMATCH = "fix_clock_time_mismatch"
    TERMIN_NEEDS_CLOCK_TIME = "termin_needs_clock_time"


_PROBLEM_MESSAGES = {
    DeliveryTimeProblem.FIX_DAYS_DIFFER: "FIX is one day: Earliest and Latest on the same date",
    DeliveryTimeProblem.FIX_CLOCK_TIME_MISMATCH: (
        "FIX is a whole day or a clock time or range: both or neither"
    ),
    DeliveryTimeProblem.TERMIN_NEEDS_CLOCK_TIME: "TERMIN needs a clock time on Latest",
}


def delivery_time_problem(
    time_type: TimeType, earliest: TimeBound, latest: TimeBound
) -> DeliveryTimeProblem | None:
    """The first structural problem of a delivery window for its time type, or None."""
    if time_type is TimeType.FIX:
        if earliest.day != latest.day:
            return DeliveryTimeProblem.FIX_DAYS_DIFFER
        if (earliest.at is None) != (latest.at is None):
            return DeliveryTimeProblem.FIX_CLOCK_TIME_MISMATCH
    elif time_type is TimeType.TERMIN and latest.at is None:
        return DeliveryTimeProblem.TERMIN_NEEDS_CLOCK_TIME
    return None


@dataclass(frozen=True)
class DeliveryTime:
    """Delivery time type and the delivery window it reads (D80, D82)."""

    time_type: TimeType
    window: TimeWindow

    def __post_init__(self) -> None:
        problem = delivery_time_problem(self.time_type, self.window.earliest, self.window.latest)
        if problem is not None:
            raise ValueError(_PROBLEM_MESSAGES[problem])

    @classmethod
    def fix(cls, day: date, start: time | None = None, end: time | None = None) -> DeliveryTime:
        """A whole day, an exact time (start only) or a time range (start and end)."""
        if start is None and end is not None:
            raise ValueError("a FIX range needs a start")
        window = TimeWindow(TimeBound(day, start), TimeBound(day, end or start))
        return cls(TimeType.FIX, window)

    @classmethod
    def termin(cls, earliest: TimeBound, latest: TimeBound) -> DeliveryTime:
        return cls(TimeType.TERMIN, TimeWindow(earliest, latest))

    @classmethod
    def eta(cls, earliest: TimeBound, latest: TimeBound) -> DeliveryTime:
        return cls(TimeType.ETA, TimeWindow(earliest, latest))

    @classmethod
    def to_be_agreed(cls, earliest: TimeBound, latest: TimeBound) -> DeliveryTime:
        return cls(TimeType.TO_BE_AGREED, TimeWindow(earliest, latest))


@dataclass(frozen=True)
class TimeCheckResult:
    level: CheckLevel
    reason: TimeCheckReason
    # Whether the check is mandatory (D77): a missing or failing mandatory check affects the
    # overall status; a non-mandatory OPEN or RISK is shown as a note.
    mandatory: bool
    # When handling starts, in UTC (convert to the location's time zone for display): the given
    # planned handling or the arrival; for FIX its Earliest if that is later (the vehicle waits).
    handling_start: datetime | None = None
    # How long the vehicle waits from arrival until handling starts. For FIX the wait before
    # Earliest is not charged to the customer (D82).
    wait: timedelta | None = None
    # Time left before the clock time (negative when late); only when the time has a clock time.
    # For TERMIN with a handling duration it is measured from the end of unloading.
    slack: timedelta | None = None


def evaluate(
    delivery: DeliveryTime,
    arrival: datetime,
    location_tz: ZoneInfo,
    margin: timedelta = DEFAULT_MARGIN,
    planned_handling: datetime | None = None,
    handling_duration: timedelta | None = None,
) -> TimeCheckResult:
    """Compare a Node's planned arrival (and planned handling, if set) with the delivery time.

    Without `planned_handling` handling starts at arrival. A FIX delivery waits for its Earliest
    on the FIX day: handling starts at Earliest at the soonest. A FIX arrival or handling on
    another local day than the FIX day is BLOCKED (wrong plan), handling after Latest on the FIX
    day a RISK. `handling_duration` only
    matters for TERMIN, whose deadline applies to the end of unloading.

    A planned handling before the arrival is an input error and raises ValueError; Plan Check must
    not pass one.
    """
    _require_aware(arrival, "arrival")
    if planned_handling is not None:
        _require_aware(planned_handling, "planned_handling")
    if margin < timedelta(0):
        raise ValueError("margin must not be negative")
    if handling_duration is not None and handling_duration < timedelta(0):
        raise ValueError("handling_duration must not be negative")
    t = delivery.time_type
    mandatory = t in (TimeType.FIX, TimeType.TERMIN)

    if t is TimeType.TO_BE_AGREED:
        return TimeCheckResult(CheckLevel.OPEN, TimeCheckReason.TIME_TO_BE_AGREED, mandatory=False)

    bound = delivery.window.latest
    arrival_utc = _utc(arrival)
    start = _utc(delivery.window.earliest.start_instant(location_tz))
    end = _utc(bound.end_instant(location_tz))

    if planned_handling is not None:
        handling = _utc(planned_handling)
        if handling < arrival_utc:
            raise ValueError("planned_handling must not be before arrival")
    else:
        handling = arrival_utc
    wrong_day = False
    if t is TimeType.FIX:
        # The vehicle comes on the FIX day and waits there for Earliest; arriving or handling on
        # another day is a wrong plan, not a wait.
        # An early arrival without a planned handling still shows its wait until Earliest: the
        # wait before the FIX time is not charged to the customer (D82).
        arrival_day = arrival_utc.astimezone(location_tz).date()
        if planned_handling is None or handling.astimezone(location_tz).date() == bound.day:
            handling = max(handling, start)
        wrong_day = arrival_day != bound.day or handling.astimezone(location_tz).date() != bound.day
    wait = handling - arrival_utc if handling > arrival_utc else None

    checked = handling
    if t is TimeType.TERMIN and handling_duration is not None:
        checked = handling + handling_duration
    slack = end - checked if bound.at is not None else None
    # A clock time is the last allowed instant; a date-only end is the following midnight.
    late = checked > end if bound.at is not None else checked >= end

    def result(level: CheckLevel, reason: TimeCheckReason) -> TimeCheckResult:
        return TimeCheckResult(level, reason, mandatory, handling, wait, slack)

    if t is TimeType.FIX:
        if wrong_day:
            return result(CheckLevel.BLOCKED, TimeCheckReason.WRONG_DAY)
        if late:
            return result(CheckLevel.RISK, TimeCheckReason.LATE)
    elif t is TimeType.TERMIN:
        if late:
            return result(CheckLevel.RISK, TimeCheckReason.LATE)
        if slack is not None and slack < margin:
            return result(CheckLevel.RISK, TimeCheckReason.WITHIN_MARGIN)
    elif late:
        return result(CheckLevel.RISK, TimeCheckReason.AFTER_ETA)

    reason = TimeCheckReason.WAITS if wait is not None else TimeCheckReason.ON_TIME
    return result(CheckLevel.OK, reason)


# --- Saving an order: clock times that do not exist at the location (D80) ---------------------


def skipped_clock_times(window: TimeWindow, tz: ZoneInfo) -> tuple[TimeBound, ...]:
    """The bounds of a window whose clock time does not exist at the location.

    A clock time skipped by a daylight saving change (e.g. 03:30 when clocks go 03:00 -> 04:00) is
    rejected when the order is saved, in the location's time zone, not only in Plan Check. A bound
    without a clock time never counts: a date alone has no skipped time.
    """
    skipped = []
    for bound in (window.earliest, window.latest):
        if bound.at is None:
            continue
        try:
            _local_instant(bound.day, bound.at, tz)
        except ValueError:
            skipped.append(bound)
    return tuple(skipped)


def validate_window_in_zone(window: TimeWindow, tz: ZoneInfo) -> None:
    """Raise ValueError when a clock time of the window does not exist at the location."""
    skipped = skipped_clock_times(window, tz)
    if skipped:
        first = skipped[0]
        raise ValueError(f"{first.day} {first.at} does not exist in {tz.key} (daylight saving)")


def delivery_precedes_pickup(
    pickup: TimeWindow, delivery: TimeWindow, *, pickup_tz: ZoneInfo, delivery_tz: ZoneInfo
) -> bool:
    """True when the delivery window ends before the pickup window starts.

    Each window is read in its own location's time zone (a pickup in Finland and a delivery in
    Germany differ by an hour), so this cannot be a database CHECK. Windows that overlap or touch
    at a clock time are fine; a bound whose clock time does not exist raises ValueError (see
    `validate_window_in_zone`).
    """
    pickup_start = _utc(pickup.earliest.start_instant(pickup_tz))
    delivery_end = _utc(delivery.latest.end_instant(delivery_tz))
    if delivery.latest.at is None:
        # A date-only Latest ends at the midnight after that day (exclusive): a pickup starting
        # at that midnight comes after the whole delivery day.
        return delivery_end <= pickup_start
    return delivery_end < pickup_start

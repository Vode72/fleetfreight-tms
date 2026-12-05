"""Order times: recommended windows and the delivery time type (D80, D82). Pure domain module.

An order has two kinds of time (D80 as refined on 4.12.2026):

1. A recommended window, Earliest and Latest, separately for pickup and for delivery. Both bounds
   are required when the order is opened. They are recommendations for planning, suggestions and
   optimisation, and never produce a Plan Check result on their own (`TimeWindow`).
2. For delivery only, a time type chosen from a list, followed by the time itself
   (`DeliveryTime`). Pickup has no time type. The customer may have a default time type that the
   order starts with.

A time is a date with an optional clock time, in the location's local time (as the customer
states it).

| Time type    | Time given                 | Binding                                         |
|--------------|----------------------------|-------------------------------------------------|
| FIX          | date, optional clock time  | exact: not before, not after                    |
| TERMIN       | date and clock time        | deadline: unloading done by then, earlier is OK |
| ETA          | date, optional clock time  | estimate, not binding                           |
| TO_BE_AGREED | none                       | agreed with the receiver later                  |

Plan Check (D77), through `evaluate`:
- FIX: arriving early is OK (the vehicle waits and handling starts at the fixed time or at the
  start of the fixed day). Handling planned before it is BLOCKED (e.g. no early unloading: the
  warehouse is full or the goods go straight onto another trailer); handling after it is
  BLOCKED. No margin; the clock time is checked against the location's opening hours separately.
- TERMIN: the time is a deadline ("by"), not a booking (D82 refinement). Arriving earlier is
  always OK and nobody waits for it. When a handling duration is given, the end of unloading is
  compared with the deadline, otherwise the start of handling (by default the arrival). After
  the deadline is a RISK; within the margin before it is a RISK.
- ETA: not binding. Handling after the estimate is a RISK.
- TO_BE_AGREED: a non-mandatory OPEN; the trip can be planned and confirmed, and the time is
  agreed later.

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
    EARLY = "early"  # FIX: handling planned before the fixed time; not allowed
    WITHIN_MARGIN = "within_margin"  # TERMIN: less than the margin left before the deadline
    LATE = "late"  # FIX or TERMIN: after the fixed time or the deadline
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
    """Recommended Earliest and Latest for pickup or delivery (D80). Both are required.

    A recommendation for planning, suggestions and optimisation; it does not bind and gives no
    Plan Check result.
    """

    earliest: TimeBound
    latest: TimeBound

    def __post_init__(self) -> None:
        if self.latest.sort_key(end_of_day=True) < self.earliest.sort_key(end_of_day=False):
            raise ValueError("Latest must not be before Earliest")


@dataclass(frozen=True)
class DeliveryTime:
    """Delivery time type and the time chosen for it (D80, D82). Build it with the class methods."""

    time_type: TimeType
    at: TimeBound | None = None

    def __post_init__(self) -> None:
        if self.time_type is TimeType.TO_BE_AGREED:
            if self.at is not None:
                raise ValueError("TO_BE_AGREED has no time")
            return
        if self.at is None:
            raise ValueError(f"{self.time_type} needs a time")
        if self.time_type is TimeType.TERMIN and self.at.at is None:
            raise ValueError("TERMIN needs a clock time")

    @classmethod
    def fix(cls, day: date, at: time | None = None) -> DeliveryTime:
        return cls(TimeType.FIX, TimeBound(day, at))

    @classmethod
    def termin(cls, day: date, at: time) -> DeliveryTime:
        return cls(TimeType.TERMIN, TimeBound(day, at))

    @classmethod
    def eta(cls, day: date, at: time | None = None) -> DeliveryTime:
        return cls(TimeType.ETA, TimeBound(day, at))

    @classmethod
    def to_be_agreed(cls) -> DeliveryTime:
        return cls(TimeType.TO_BE_AGREED)


@dataclass(frozen=True)
class TimeCheckResult:
    level: CheckLevel
    reason: TimeCheckReason
    # Whether the check is mandatory (D77): a missing or failing mandatory check affects the
    # overall status; a non-mandatory OPEN or RISK is shown as a note.
    mandatory: bool
    # When handling starts, in UTC (convert to the location's time zone for display): the given
    # planned handling; otherwise the arrival, or for FIX the fixed time if that is later.
    handling_start: datetime | None = None
    # How long the vehicle waits from arrival until handling starts.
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

    Without `planned_handling` handling starts at arrival, except that a FIX delivery waits for
    its fixed time. `handling_duration` only matters for TERMIN, whose deadline applies to the
    end of unloading.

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

    if t is TimeType.TO_BE_AGREED or delivery.at is None:
        return TimeCheckResult(CheckLevel.OPEN, TimeCheckReason.TIME_TO_BE_AGREED, mandatory=False)

    bound = delivery.at
    arrival_utc = _utc(arrival)
    start = _utc(bound.start_instant(location_tz))
    end = _utc(bound.end_instant(location_tz))

    if planned_handling is not None:
        handling = _utc(planned_handling)
        if handling < arrival_utc:
            raise ValueError("planned_handling must not be before arrival")
    elif t is TimeType.FIX:
        handling = max(arrival_utc, start)
    else:
        handling = arrival_utc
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
        if handling < start:
            return result(CheckLevel.BLOCKED, TimeCheckReason.EARLY)
        if late:
            return result(CheckLevel.BLOCKED, TimeCheckReason.LATE)
    elif t is TimeType.TERMIN:
        if late:
            return result(CheckLevel.RISK, TimeCheckReason.LATE)
        if slack is not None and slack < margin:
            return result(CheckLevel.RISK, TimeCheckReason.WITHIN_MARGIN)
    elif late:
        return result(CheckLevel.RISK, TimeCheckReason.AFTER_ETA)

    reason = TimeCheckReason.WAITS if wait is not None else TimeCheckReason.ON_TIME
    return result(CheckLevel.OK, reason)

"""Booked time slots at a Node (D120, D82). Pure domain module.

A booking is an agreement a person made with the loading or unloading place, so its state is
stored (`node_appointments`): requested, then booked, or cancelled with a reason. A Node has at
most one booked slot. Moving it is a new row that replaces the old one: the old slot stays in
force until the new one is confirmed, and is then cancelled with a reason. Whether a booking is
needed is the place's own setting (`booking_required`).

Plan Check (D77, D82 and D120 as refined on 25. and 27.12.2026):
- a needed booking is missing: a note (OPEN, not mandatory), and RISK less than 24 hours before
  the arrival. A requested slot is not a booking yet;
- arriving before the booked slot is OK: the vehicle waits, and handling starts when the slot
  starts. The order's FIX or TERMIN time is compared with that start;
- arriving after the booked slot is a RISK;
- arriving before the FIX day stays BLOCKED (domain.time_types), also when the slot is on it.

The booking and the order's delivery time are judged side by side and the stricter one wins.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from domain.time_types import (
    DEFAULT_MARGIN,
    CheckLevel,
    DeliveryTime,
    TimeCheckResult,
    TimeType,
    evaluate,
)

MISSING_BOOKING_RISK = timedelta(hours=24)


class AppointmentStatus(StrEnum):
    REQUESTED = "requested"
    BOOKED = "booked"
    CANCELLED = "cancelled"


class AppointmentChannel(StrEnum):
    PORTAL = "portal"
    PHONE = "phone"
    EMAIL = "email"
    API = "api"


_ALLOWED: frozenset[tuple[AppointmentStatus, AppointmentStatus]] = frozenset(
    {
        (AppointmentStatus.REQUESTED, AppointmentStatus.BOOKED),
        (AppointmentStatus.REQUESTED, AppointmentStatus.CANCELLED),
        (AppointmentStatus.BOOKED, AppointmentStatus.CANCELLED),
    }
)


class ForbiddenAppointmentTransition(ValueError):
    code = "forbidden_transition"


def transition(current: AppointmentStatus, target: AppointmentStatus) -> AppointmentStatus:
    if (current, target) not in _ALLOWED:
        raise ForbiddenAppointmentTransition(f"{current.value} -> {target.value} is not allowed")
    return target


@dataclass(frozen=True)
class Appointment:
    """The part of a `node_appointments` row the rules read; all rows of one Node."""

    id: uuid.UUID
    status: AppointmentStatus
    replaces_id: uuid.UUID | None = None


class AppointmentProblem(StrEnum):
    REQUEST_OPEN = "request_open"  # confirm or cancel the open request first
    BOOKING_IN_FORCE = "booking_in_force"  # the new row must replace the booked one
    REPLACES_UNKNOWN = "replaces_unknown"  # not a booking of this Node


class AppointmentNotAllowed(ValueError):
    code = "appointment_not_allowed"

    def __init__(self, problem: AppointmentProblem) -> None:
        super().__init__(f"the appointment cannot be added: {problem.value}")
        self.problem = problem


def in_force(appointments: Sequence[Appointment]) -> Appointment | None:
    """The booked slot that binds the driver, also while a new one is being asked for. When a row
    that replaces it is booked, this is the one to cancel first, with a reason."""
    return next((a for a in appointments if a.status is AppointmentStatus.BOOKED), None)


def ensure_can_add(
    appointments: Sequence[Appointment],
    replaces_id: uuid.UUID | None,
    status: AppointmentStatus = AppointmentStatus.REQUESTED,
) -> None:
    """Raise AppointmentNotAllowed when a new row does not fit. A slot booked at once needs the old
    one cancelled first, in the same transaction; a request stands beside it."""
    if any(a.status is AppointmentStatus.REQUESTED for a in appointments):
        raise AppointmentNotAllowed(AppointmentProblem.REQUEST_OPEN)
    if replaces_id is not None and replaces_id not in {a.id for a in appointments}:
        raise AppointmentNotAllowed(AppointmentProblem.REPLACES_UNKNOWN)
    booked = in_force(appointments)
    if booked is not None and (booked.id != replaces_id or status is AppointmentStatus.BOOKED):
        raise AppointmentNotAllowed(AppointmentProblem.BOOKING_IN_FORCE)


def _aware(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value


@dataclass(frozen=True)
class Slot:
    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        # Compared as instants: two times in one zone would be compared by the wall clock.
        if _aware(self.end, "end").timestamp() < _aware(self.start, "start").timestamp():
            raise ValueError("a slot must not end before it starts")


class BookingReason(StrEnum):
    BOOKED = "booked"
    WAITS_FOR_SLOT = "waits_for_slot"
    AFTER_SLOT = "after_slot"
    BOOKING_MISSING = "booking_missing"
    BOOKING_MISSING_SOON = "booking_missing_soon"


@dataclass(frozen=True)
class BookingCheck:
    level: CheckLevel
    reason: BookingReason
    wait: timedelta | None = None
    # False: shown as a note, does not set the trip's level (D77).
    mandatory: bool = True


def check_booking(
    *, booking_required: bool, booked: Slot | None, arrival: datetime | None, now: datetime
) -> BookingCheck | None:
    """The booking's own result, or None when there is nothing to check. `booked` is the slot in
    state booked; `arrival` is None while the trip has no times yet."""
    _aware(now, "now")
    if arrival is not None:
        _aware(arrival, "arrival")
    if booked is None:
        if not booking_required:
            return None
        if arrival is not None and arrival.timestamp() - now.timestamp() < (
            MISSING_BOOKING_RISK.total_seconds()
        ):
            return BookingCheck(CheckLevel.RISK, BookingReason.BOOKING_MISSING_SOON)
        return BookingCheck(CheckLevel.OPEN, BookingReason.BOOKING_MISSING, mandatory=False)
    if arrival is None:
        return BookingCheck(CheckLevel.OK, BookingReason.BOOKED)
    if arrival.timestamp() > booked.end.timestamp():
        return BookingCheck(CheckLevel.RISK, BookingReason.AFTER_SLOT)
    wait = timedelta(seconds=booked.start.timestamp() - arrival.timestamp())
    if wait > timedelta(0):
        return BookingCheck(CheckLevel.OK, BookingReason.WAITS_FOR_SLOT, wait)
    return BookingCheck(CheckLevel.OK, BookingReason.BOOKED)


def handling_start(
    arrival: datetime, booked: Slot | None, planned_handling: datetime | None = None
) -> datetime:
    """When handling can start: the latest of the arrival, the booked start and the plan."""
    times = [
        arrival,
        *([booked.start] if booked else []),
        *([planned_handling] if planned_handling else []),
    ]
    return max(times, key=lambda t: _aware(t, "time").timestamp())


def check_delivery_time(
    delivery: DeliveryTime,
    arrival: datetime,
    location_tz: ZoneInfo,
    booked: Slot | None,
    margin: timedelta = DEFAULT_MARGIN,
    planned_handling: datetime | None = None,
    handling_duration: timedelta | None = None,
) -> TimeCheckResult:
    """The order's delivery time judged with the booked slot (D82 as refined on 25.12.2026)."""
    if (
        planned_handling is not None
        and _aware(planned_handling, "planned_handling").timestamp()
        < _aware(arrival, "arrival").timestamp()
    ):
        raise ValueError("handling cannot start before the arrival")
    start = planned_handling
    if booked is not None:
        start = handling_start(arrival, booked, planned_handling)
        if start.timestamp() == arrival.timestamp():
            # No wait for the slot: FIX still waits for its own Earliest.
            start = None
    return evaluate(delivery, arrival, location_tz, margin, start, handling_duration)


class SlotProblem(StrEnum):
    """The booked slot does not suit the order's delivery time: a warning when booking (RISK)."""

    ENDS_AFTER_DEADLINE = "ends_after_deadline"  # TERMIN
    OUTSIDE_FIX_TIME = "outside_fix_time"


def slot_problem(slot: Slot, delivery: DeliveryTime, location_tz: ZoneInfo) -> SlotProblem | None:
    window = delivery.window
    end = window.latest.end_instant(location_tz).timestamp()
    if delivery.time_type is TimeType.TERMIN and slot.end.timestamp() > end:
        return SlotProblem.ENDS_AFTER_DEADLINE
    if delivery.time_type is TimeType.FIX:
        # Handling at any moment of the slot must suit the FIX time, so all of it is inside; an
        # exact FIX time has no length, and a slot starting at it is what was agreed.
        start = window.earliest.start_instant(location_tz).timestamp()
        exact = window.latest.at is not None and start == end
        last = slot.start.timestamp() if exact else slot.end.timestamp()
        if slot.start.timestamp() < start or last > end:
            return SlotProblem.OUTSIDE_FIX_TIME
    return None


# The strictest first: a missing mandatory fact comes before a risk (D77).
_STRICTNESS = (CheckLevel.BLOCKED, CheckLevel.OPEN, CheckLevel.RISK, CheckLevel.OK)


def combined_level(booking: BookingCheck | None, delivery: TimeCheckResult | None) -> CheckLevel:
    """The stricter of the two (D82). A missing booking and a delivery time still to be agreed are
    OPEN but not mandatory: they are shown as notes and do not set the level (D77, D120)."""
    levels: list[CheckLevel] = []
    if booking is not None and (booking.mandatory or booking.level is not CheckLevel.OPEN):
        levels.append(booking.level)
    if delivery is not None and (delivery.mandatory or delivery.level is not CheckLevel.OPEN):
        levels.append(delivery.level)
    return min(levels, key=_STRICTNESS.index, default=CheckLevel.OK)

"""Trip and Job state chains, the price lock and the trip code (D50, D53, D98, D146, D151)."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from domain import job_states, trip_states
from domain.carrier_rates import (
    CarrierAgreement,
    CarrierMarker,
    CarrierRate,
    OpeningBlock,
    PriceWarning,
)
from domain.job_states import ForbiddenJobTransition, JobStatus
from domain.jobs import (
    CarrierLocked,
    DriverPeriod,
    JobOpeningBlocked,
    carrier_change_relocks,
    lock_price,
    validate_driver_periods,
    validate_truck,
)
from domain.locations import LocationType
from domain.parties import CarrierType
from domain.trip_codes import format_trip_code
from domain.trip_states import (
    CancellationBlock,
    CancellationBlocked,
    ForbiddenTripTransition,
    PlanningBlock,
    PlanningBlocked,
    TripStatus,
    assigns_trip_code,
    planning_blocks,
)
from domain.trip_vocabulary import NodeType, location_fits

T = TripStatus
J = JobStatus

TRIP_ALLOWED = {
    (T.DRAFT, T.PLANNED),
    (T.DRAFT, T.CANCELLED),
    (T.PLANNED, T.CONFIRMED),
    (T.PLANNED, T.CANCELLED),
    (T.CONFIRMED, T.IN_PROGRESS),
    (T.CONFIRMED, T.CANCELLED),
    (T.IN_PROGRESS, T.LOADS_DELIVERED),
    (T.LOADS_DELIVERED, T.CLOSED),
    (T.LOADS_DELIVERED, T.IN_PROGRESS),
}
JOB_ALLOWED = {
    (J.OPEN, J.ASSIGNED),
    (J.OPEN, J.CANCELLED),
    (J.ASSIGNED, J.CONFIRMED),
    (J.ASSIGNED, J.CANCELLED),
    (J.CONFIRMED, J.IN_PROGRESS),
    (J.CONFIRMED, J.CANCELLED),
    (J.IN_PROGRESS, J.DONE),
}


@pytest.mark.parametrize(("current", "target"), [(a, b) for a in T for b in T])
def test_every_trip_transition(current: TripStatus, target: TripStatus) -> None:
    if (current, target) in TRIP_ALLOWED:
        assert trip_states.transition(current, target) is target
    else:
        with pytest.raises(ForbiddenTripTransition):
            trip_states.transition(current, target)
    assert assigns_trip_code(current, target) == ((current, target) == (T.PLANNED, T.CONFIRMED))


@pytest.mark.parametrize(("current", "target"), [(a, b) for a in J for b in J])
def test_every_job_transition(current: JobStatus, target: JobStatus) -> None:
    if (current, target) in JOB_ALLOWED:
        assert job_states.transition(current, target) is target
    else:
        with pytest.raises(ForbiddenJobTransition):
            job_states.transition(current, target)


def test_planning_needs_an_order_a_whole_chain_and_a_load_unit() -> None:
    assert planning_blocks(
        orders=0, legs=0, chain_ok=True, load_ok=True, has_load_unit=False, tractor_transfer=False
    ) == (PlanningBlock.NO_ORDER, PlanningBlock.NO_LEGS, PlanningBlock.LOAD_UNIT_MISSING)
    assert planning_blocks(
        orders=1, legs=2, chain_ok=False, load_ok=False, has_load_unit=True, tractor_transfer=False
    ) == (PlanningBlock.BROKEN_CHAIN, PlanningBlock.BROKEN_LOAD)
    # only a tractor transfer goes without a load unit
    assert not planning_blocks(
        orders=1, legs=1, chain_ok=True, load_ok=True, has_load_unit=False, tractor_transfer=True
    )
    assert trip_states.plan(T.DRAFT, ()) is T.PLANNED
    with pytest.raises(PlanningBlocked):
        trip_states.plan(T.DRAFT, (PlanningBlock.NO_LEGS,))
    with pytest.raises(ForbiddenTripTransition):
        trip_states.plan(T.CONFIRMED, ())


def test_a_trip_is_cancelled_only_before_execution_d50() -> None:
    assert trip_states.cancel(T.CONFIRMED, leg_realised=False, job_in_progress=False, handled=False)
    with pytest.raises(CancellationBlocked) as error:
        trip_states.cancel(T.CONFIRMED, leg_realised=True, job_in_progress=True, handled=False)
    assert error.value.blocks == (
        CancellationBlock.LEG_REALISED,
        CancellationBlock.JOB_IN_PROGRESS,
    )
    with pytest.raises(ForbiddenTripTransition):
        trip_states.cancel(T.IN_PROGRESS, leg_realised=False, job_in_progress=False, handled=False)


def test_trip_code_format() -> None:
    assert format_trip_code(123) == "TR-000123"
    assert format_trip_code(1234567) == "TR-1234567"
    with pytest.raises(ValueError):
        format_trip_code(0)
    with pytest.raises(TypeError):
        format_trip_code(True)


def test_port_and_terminal_nodes_need_their_kind_of_place() -> None:
    assert location_fits(NodeType.PORT_ARRIVAL, LocationType.PORT)
    assert not location_fits(NodeType.PORT_ARRIVAL, LocationType.TERMINAL)
    assert not location_fits(NodeType.TERMINAL, LocationType.DEPOT)
    assert location_fits(NodeType.LOAD_UNIT_PICKUP, LocationType.PORT)


# --- the price lock

DAY = date(2026, 12, 14)
OLD = CarrierRate(date(2026, 1, 1), date(2026, 12, 14), 12000, 15000)
NEW = CarrierRate(date(2026, 12, 15), None, 13000, 16000)
SUB = CarrierType.SUBCONTRACTOR


def test_a_contract_job_locks_the_rate_of_the_confirmation_day() -> None:
    locked = lock_price(SUB, CarrierAgreement.CONTRACT, [OLD, NEW], DAY, None, execution_held=False)
    assert (locked.marker, locked.rate, locked.warnings) == (CarrierMarker.CONTRACT, OLD, ())


def test_a_missing_contract_rate_is_a_warning_not_a_block() -> None:
    locked = lock_price(SUB, CarrierAgreement.CONTRACT, [NEW], DAY, None, execution_held=False)
    assert locked.rate is None and locked.warnings == (PriceWarning.RATE_MISSING,)


def test_a_spot_job_needs_its_agreed_price_first() -> None:
    with pytest.raises(JobOpeningBlocked) as error:
        lock_price(SUB, CarrierAgreement.SPOT, [], DAY, None, execution_held=False)
    assert error.value.blocks == (OpeningBlock.AGREED_PRICE_MISSING,)
    locked = lock_price(
        SUB, CarrierAgreement.SPOT, [], DAY, Decimal("450.00"), execution_held=False
    )
    assert locked.agreed == Decimal("450.00") and locked.rate is None
    with pytest.raises(JobOpeningBlocked) as error:  # D117
        lock_price(CarrierType.OWN, None, [], DAY, None, execution_held=True)
    assert error.value.blocks == (OpeningBlock.EXECUTION_HOLD,)


def test_an_agreed_price_does_not_follow_to_another_kind_of_carrier() -> None:
    assert (
        lock_price(CarrierType.OWN, None, [], DAY, None, execution_held=False).marker
        is CarrierMarker.OWN
    )
    with pytest.raises(ValueError, match="no agreed price"):
        lock_price(
            SUB, CarrierAgreement.CONTRACT, [OLD], DAY, Decimal("450.00"), execution_held=False
        )


def test_a_new_carrier_relocks_a_confirmed_job_and_is_refused_later() -> None:
    assert not carrier_change_relocks(J.OPEN)
    assert not carrier_change_relocks(J.ASSIGNED)
    assert carrier_change_relocks(J.CONFIRMED)
    for status in (J.IN_PROGRESS, J.DONE, J.CANCELLED):
        with pytest.raises(CarrierLocked):
            carrier_change_relocks(status)


def test_only_a_subcontractor_may_lack_the_truck_d20() -> None:
    validate_truck(SUB, has_truck=False)
    validate_truck(CarrierType.OWN, has_truck=True)
    with pytest.raises(ValueError):
        validate_truck(CarrierType.OWN, has_truck=False)


def _at(hour: int) -> datetime:
    return datetime(2026, 12, 14, hour, tzinfo=UTC)


def test_the_drivers_of_a_job_follow_each_other() -> None:
    first, second = DriverPeriod(None, _at(12)), DriverPeriod(_at(12), None)
    validate_driver_periods([])
    validate_driver_periods([DriverPeriod(None, None)])
    validate_driver_periods([second, first])
    for broken in (
        [first, DriverPeriod(_at(11), None)],
        [first, DriverPeriod(None, _at(8))],
        [DriverPeriod(None, None), second],
        [DriverPeriod(_at(12), _at(12))],
    ):
        with pytest.raises(ValueError):
            validate_driver_periods(broken)


def test_a_loaded_trailer_without_a_tractor_keeps_its_trip() -> None:
    with pytest.raises(trip_states.CancellationBlocked) as error:
        trip_states.cancel(T.PLANNED, leg_realised=False, job_in_progress=False, handled=True)
    assert error.value.blocks == (trip_states.CancellationBlock.HANDLED,)

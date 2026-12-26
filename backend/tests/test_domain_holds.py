import uuid
from datetime import UTC, datetime

import pytest

from domain.holds import (
    EffectiveHold,
    HeldError,
    Hold,
    HoldCategory,
    HoldNotAllowed,
    HoldOrigin,
    HoldSource,
    HoldType,
    blocking,
    can_hold_order,
    effective_holds_for_order,
    ensure_not_held,
    ensure_order_can_be_held,
    holds_of_trip,
    holds_on_job,
    holds_on_trip,
    may_release,
    may_set,
    validate_reason,
)
from domain.order_states import OrderStatus
from domain.roles import Role

ORDER = uuid.uuid4()
ORDERER = uuid.uuid4()
PAYER = uuid.uuid4()
OTHER = uuid.uuid4()
RELEASED = datetime(2026, 12, 1, tzinfo=UTC)


def hold(hold_type: HoldType = HoldType.PLANNING, **target: object) -> Hold:
    return Hold(uuid.uuid4(), hold_type, HoldCategory.CREDIT, "Demo reason", **target)  # type: ignore[arg-type]


def origins(holds: list[Hold], payer: uuid.UUID | None = PAYER) -> list[tuple[Hold, HoldOrigin]]:
    return [(e.hold, e.origin) for e in effective_holds_for_order(ORDER, ORDERER, payer, holds)]


def test_values_follow_d117_and_d125() -> None:
    assert {c.value for c in HoldCategory} == {
        "customs",
        "credit",
        "documents",
        "damage",
        "compliance",
        "customer_request",
        "insurance",
        "other",
    }
    assert [t.value for t in HoldType] == ["planning", "execution", "invoicing"]
    assert [s.value for s in HoldSource] == ["manual", "customs_event", "deviation", "system"]


def test_the_orders_own_hold_applies() -> None:
    own = hold(order_id=ORDER)
    assert origins([own, hold(order_id=OTHER)]) == [(own, HoldOrigin.ORDER)]


def test_a_customers_hold_applies_as_orderer_and_as_payer() -> None:
    as_orderer, as_payer = hold(customer_id=ORDERER), hold(customer_id=PAYER)
    result = origins([as_orderer, as_payer, hold(customer_id=OTHER)])
    assert result == [
        (as_orderer, HoldOrigin.CUSTOMER_AS_ORDERER),
        (as_payer, HoldOrigin.CUSTOMER_AS_PAYER),
    ]


def test_a_customer_that_is_orderer_and_payer_is_reported_once() -> None:
    both = hold(customer_id=ORDERER)
    assert origins([both], payer=ORDERER) == [(both, HoldOrigin.CUSTOMER_AS_ORDERER)]


def test_no_payer_yet() -> None:
    assert origins([hold(customer_id=PAYER)], payer=None) == []


def test_released_holds_and_carrier_holds_do_not_reach_orders() -> None:
    released = hold(order_id=ORDER, released_at=RELEASED)
    carrier = hold(carrier_id=uuid.uuid4())
    assert origins([released, carrier]) == []
    assert not released.is_active and carrier.is_active


def test_blocking_picks_the_kind_of_work() -> None:
    planning = hold(HoldType.PLANNING, order_id=ORDER)
    invoicing = hold(HoldType.INVOICING, customer_id=ORDERER)
    effective = effective_holds_for_order(ORDER, ORDERER, PAYER, [planning, invoicing])
    assert [e.hold for e in blocking(effective, HoldType.PLANNING)] == [planning]
    assert [e.hold for e in blocking(effective, HoldType.INVOICING)] == [invoicing]
    assert blocking(effective, HoldType.EXECUTION) == []
    assert isinstance(effective[0], EffectiveHold)


def test_a_hold_has_exactly_one_target() -> None:
    with pytest.raises(ValueError):
        hold()
    with pytest.raises(ValueError):
        hold(customer_id=ORDERER, order_id=ORDER)


def test_reasons_are_required_and_trimmed() -> None:
    assert validate_reason("  customs inspection  ") == "customs inspection"
    with pytest.raises(ValueError, match="reason"):
        validate_reason("   ")
    with pytest.raises(ValueError, match="release reason"):
        validate_reason("", "release reason")


# --- an order's own hold needs an order beyond the draft and the quote (D136)


@pytest.mark.parametrize("status", list(OrderStatus))
def test_only_a_draft_and_a_quote_cannot_be_held(status: OrderStatus) -> None:
    allowed = status not in (OrderStatus.DRAFT, OrderStatus.QUOTE)
    assert can_hold_order(status) is allowed
    if allowed:
        ensure_order_can_be_held(status)
    else:
        with pytest.raises(HoldNotAllowed) as error:
            ensure_order_can_be_held(status)
        assert error.value.code == "hold_not_allowed" and error.value.status is status


def test_the_domain_states_match_the_database_trigger() -> None:
    from domain.holds import STATES_WITHOUT_ORDER_HOLD

    assert {s.value for s in STATES_WITHOUT_ORDER_HOLD} == {"draft", "quote"}


TRIP, JOB, CARRIER = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def test_a_trips_hold_applies_to_its_orders() -> None:
    held = hold(trip_id=TRIP)
    assert effective_holds_for_order(ORDER, ORDERER, PAYER, [held]) == []
    found = effective_holds_for_order(ORDER, ORDERER, PAYER, [held], {TRIP})
    assert found == [EffectiveHold(held, HoldOrigin.TRIP)]


def test_a_trip_shows_the_holds_of_its_orders_and_jobs_once() -> None:
    customer, own = hold(customer_id=ORDERER), hold(trip_id=TRIP)
    job, carrier = hold(job_id=JOB), hold(carrier_id=CARRIER)
    others = [
        hold(trip_id=uuid.uuid4()),
        hold(job_id=uuid.uuid4()),
        hold(carrier_id=uuid.uuid4()),
        hold(trip_id=TRIP, released_at=RELEASED),
    ]
    inherited = [EffectiveHold(customer, HoldOrigin.CUSTOMER_AS_ORDERER)]
    # two orders of one customer, and the trip's own hold also seen through an order
    orders = {ORDER: inherited, OTHER: [*inherited, EffectiveHold(own, HoldOrigin.TRIP)]}
    holds = [own, job, carrier, *others]
    of_trip = holds_of_trip(TRIP, orders, holds)
    # planning, and the trip's other Jobs, do not stop for a Job or its carrier (D18, D125)
    assert sorted(h.id for h in of_trip) == sorted([own.id, customer.id])
    found = holds_on_trip(of_trip, {JOB: CARRIER}, holds)
    assert sorted(h.id for h in found) == sorted(h.id for h in (own, job, carrier, customer))


def test_the_hold_of_an_orders_other_trip_does_not_spread() -> None:
    other = hold(trip_id=uuid.uuid4())
    orders = {ORDER: [EffectiveHold(other, HoldOrigin.TRIP)]}
    assert holds_of_trip(TRIP, orders, [other]) == []


def test_a_job_stops_for_its_own_its_carriers_and_its_trips_holds() -> None:
    job, carrier, trip = hold(job_id=JOB), hold(carrier_id=CARRIER), hold(trip_id=TRIP)
    assert holds_on_job(JOB, CARRIER, [trip], [job, carrier, trip]) == [job, carrier, trip]
    assert holds_on_job(JOB, None, [], [carrier, hold(job_id=uuid.uuid4())]) == []


def test_a_hold_stops_its_own_kind_of_work() -> None:
    planning = hold(trip_id=TRIP)
    ensure_not_held([planning], HoldType.EXECUTION)
    ensure_not_held([hold(trip_id=TRIP, released_at=RELEASED)], HoldType.PLANNING)
    for hold_type in HoldType:
        with pytest.raises(HeldError) as error:
            ensure_not_held([hold(hold_type, trip_id=TRIP)], hold_type)
        assert error.value.code == f"hold_{hold_type.value}"


def test_who_sets_and_releases_a_hold() -> None:
    def customs(hold_type: HoldType) -> Hold:
        return Hold(uuid.uuid4(), hold_type, HoldCategory.CUSTOMS, "Demo", trip_id=TRIP)

    for hold_type in (HoldType.PLANNING, HoldType.EXECUTION):
        assert may_release(Role.PLANNER, customs(hold_type))
        assert not may_release(Role.VIEWER, customs(hold_type))
        # a credit hold waits for an admin (D122)
        assert not may_release(Role.PLANNER, hold(hold_type, trip_id=TRIP))
        assert may_release(Role.ADMIN, hold(hold_type, trip_id=TRIP))
    assert not may_release(Role.PLANNER, customs(HoldType.INVOICING))
    assert may_release(Role.ADMIN, customs(HoldType.INVOICING))
    assert may_set(Role.PLANNER) and not may_set(Role.VIEWER)

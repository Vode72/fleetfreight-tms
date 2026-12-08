import uuid
from datetime import UTC, datetime

import pytest

from domain.holds import (
    EffectiveHold,
    Hold,
    HoldCategory,
    HoldNotAllowed,
    HoldOrigin,
    HoldSource,
    HoldType,
    blocking,
    can_hold_order,
    effective_holds_for_order,
    ensure_order_can_be_held,
    validate_reason,
)
from domain.order_states import OrderStatus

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


# --- an order's own hold needs an order beyond the draft and the quote (D133)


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

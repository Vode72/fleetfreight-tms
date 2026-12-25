import pytest

from domain.order_states import (
    CODE_STATES,
    NO_CODE_STATES,
    DeletionBlock,
    DeletionBlocked,
    ForbiddenTransition,
    NotDeletable,
    OrderStatus,
    ReasonRequired,
    allowed_targets,
    assigns_order_code,
    can_transition,
    counts_in_statistics,
    ensure_deletable,
    is_deletable,
    is_in_planning,
    return_transition,
    transition,
)

S = OrderStatus

ALLOWED = {
    (S.DRAFT, S.OPEN),
    (S.QUOTE, S.QUOTED),
    (S.QUOTE, S.OPEN),
    (S.QUOTE, S.REJECTED),
    (S.QUOTED, S.OPEN),
    (S.QUOTED, S.REJECTED),
    (S.RECEIVED, S.OPEN),
    (S.RECEIVED, S.REJECTED),
    (S.OPEN, S.ROUTED),
    (S.OPEN, S.CANCELLED),
    (S.ROUTED, S.PLANNED),
    (S.ROUTED, S.CANCELLED),
    (S.PLANNED, S.IN_TRANSIT),
    (S.PLANNED, S.CANCELLED),
    (S.IN_TRANSIT, S.DELIVERED),
    (S.DELIVERED, S.INVOICED),
}
ALL_PAIRS = [(a, b) for a in S for b in S]


@pytest.mark.parametrize(("current", "target"), ALL_PAIRS)
def test_every_pair_is_allowed_or_forbidden_exactly_as_listed(
    current: OrderStatus, target: OrderStatus
) -> None:
    reason = "Demo reason"
    if (current, target) in ALLOWED:
        assert can_transition(current, target)
        assert transition(current, target, reason) is target
    else:
        assert not can_transition(current, target)
        with pytest.raises(ForbiddenTransition) as error:
            transition(current, target, reason)
        assert error.value.current is current and error.value.target is target


def test_allowed_targets_agree_with_the_list() -> None:
    for status in S:
        assert allowed_targets(status) == {b for a, b in ALLOWED if a is status}


def test_terminal_states_have_no_way_out() -> None:
    for status in (S.REJECTED, S.CANCELLED, S.INVOICED):
        assert allowed_targets(status) == frozenset()


def test_cancel_only_before_execution_d50() -> None:
    for status in (S.OPEN, S.ROUTED, S.PLANNED):
        assert can_transition(status, S.CANCELLED)
    for status in (S.DRAFT, S.QUOTE, S.IN_TRANSIT, S.DELIVERED, S.INVOICED):
        assert not can_transition(status, S.CANCELLED)


def test_return_transitions_are_not_a_users_choice() -> None:
    assert not can_transition(S.ROUTED, S.OPEN)
    assert not can_transition(S.DELIVERED, S.IN_TRANSIT)
    assert not can_transition(S.INVOICED, S.DELIVERED)
    assert not can_transition(S.OPEN, S.DRAFT)


@pytest.mark.parametrize(("current", "target"), ALL_PAIRS)
def test_return_transitions_go_one_step_back_d151(
    current: OrderStatus, target: OrderStatus
) -> None:
    returns = {
        (S.ROUTED, S.OPEN),
        (S.PLANNED, S.ROUTED),
        (S.IN_TRANSIT, S.PLANNED),
        (S.DELIVERED, S.IN_TRANSIT),
    }
    if (current, target) in returns:
        assert return_transition(current, target) is target
    else:
        with pytest.raises(ForbiddenTransition):
            return_transition(current, target)


@pytest.mark.parametrize("target", [S.CANCELLED, S.REJECTED])
@pytest.mark.parametrize("reason", [None, "", "   "])
def test_cancel_and_reject_need_a_reason(target: OrderStatus, reason: str | None) -> None:
    current = S.OPEN if target is S.CANCELLED else S.QUOTED
    with pytest.raises(ReasonRequired):
        transition(current, target, reason)
    assert transition(current, target, "Demo: the customer asked for it") is target


def test_other_transitions_need_no_reason() -> None:
    assert transition(S.DRAFT, S.OPEN) is S.OPEN
    assert transition(S.QUOTE, S.QUOTED) is S.QUOTED


def test_a_forbidden_transition_wins_over_a_missing_reason() -> None:
    with pytest.raises(ForbiddenTransition):
        transition(S.IN_TRANSIT, S.CANCELLED)


def test_only_draft_and_quote_are_deleted() -> None:
    for status in S:
        assert is_deletable(status) == (status in (S.DRAFT, S.QUOTE))
        if status in (S.DRAFT, S.QUOTE):
            ensure_deletable(status)
        else:
            with pytest.raises(NotDeletable):
                ensure_deletable(status)


def test_order_code_is_given_on_the_first_move_to_a_code_state() -> None:
    assert assigns_order_code(S.DRAFT, S.OPEN)
    assert assigns_order_code(S.QUOTE, S.OPEN)
    assert assigns_order_code(S.QUOTED, S.OPEN)
    assert assigns_order_code(S.RECEIVED, S.OPEN)
    assert not assigns_order_code(S.QUOTE, S.QUOTED)
    assert not assigns_order_code(S.QUOTE, S.REJECTED)
    assert not assigns_order_code(S.OPEN, S.ROUTED)
    assert not assigns_order_code(S.OPEN, S.CANCELLED)


def test_code_states_are_open_and_after_including_cancelled() -> None:
    assert S.CANCELLED in CODE_STATES
    assert S.REJECTED in NO_CODE_STATES
    assert {S.DRAFT, S.QUOTE, S.QUOTED, S.RECEIVED, S.REJECTED} == NO_CODE_STATES


def test_planning_and_statistics_skip_pre_order_states_d124_d131() -> None:
    for status in (S.DRAFT, S.QUOTE, S.QUOTED, S.RECEIVED):
        assert not is_in_planning(status)
        assert not counts_in_statistics(status)
    for status in (S.OPEN, S.ROUTED, S.PLANNED, S.IN_TRANSIT):
        assert is_in_planning(status)
    assert not is_in_planning(S.CANCELLED) and not is_in_planning(S.DELIVERED)
    assert not counts_in_statistics(S.REJECTED)
    assert counts_in_statistics(S.CANCELLED) and counts_in_statistics(S.INVOICED)


def test_deletion_is_blocked_while_something_refers_to_the_order() -> None:
    ensure_deletable(OrderStatus.DRAFT, split_orders=0, holds=0)
    with pytest.raises(DeletionBlocked) as error:
        ensure_deletable(OrderStatus.DRAFT, split_orders=2, holds=1)
    assert error.value.blocks == (DeletionBlock.SPLIT_ORDERS, DeletionBlock.HOLDS)
    assert error.value.code == "deletion_blocked"
    # the state comes first: a confirmed order is not deletable, whatever refers to it
    with pytest.raises(NotDeletable):
        ensure_deletable(OrderStatus.OPEN, split_orders=1)


# --- editing (D138)


def test_orders_until_delivered_may_change_every_field() -> None:
    from domain.order_states import ALL_FIELDS, editable_fields, ensure_editable

    for current in (
        OrderStatus.DRAFT,
        OrderStatus.QUOTE,
        OrderStatus.QUOTED,
        OrderStatus.RECEIVED,
        OrderStatus.OPEN,
        OrderStatus.ROUTED,
        OrderStatus.PLANNED,
        OrderStatus.IN_TRANSIT,
    ):
        assert editable_fields(current) == {ALL_FIELDS}
        ensure_editable(current, ["load_type", "lines", "pickup_reference"])


def test_a_delivered_order_changes_its_references_notes_payer_weight_and_ldm_only() -> None:
    from domain.order_states import NotEditable, ensure_editable, is_editable

    assert is_editable(OrderStatus.DELIVERED)
    ensure_editable(OrderStatus.DELIVERED, [])
    ensure_editable(
        OrderStatus.DELIVERED,
        [
            "customer_reference",
            "po_number",
            "pickup_reference",
            "delivery_reference",
            "note_internal",
            "note_carrier",
            "note_freight_exchange",
            "payer_customer_id",
            "payer_source",
            "lines.weight_kg",
            "lines.declared_ldm",
        ],
    )
    with pytest.raises(NotEditable) as error:
        ensure_editable(
            OrderStatus.DELIVERED,
            ["note_internal", "lines", "lines.quantity", "load_type", "temperature"],
        )
    assert error.value.fields == ("lines", "lines.quantity", "load_type", "temperature")
    assert {"pickup_reference", "payer_customer_id", "lines.weight_kg"} <= error.value.allowed


@pytest.mark.parametrize(
    "current", [OrderStatus.INVOICED, OrderStatus.CANCELLED, OrderStatus.REJECTED]
)
def test_closed_orders_are_not_edited_even_without_changes(current: OrderStatus) -> None:
    from domain.order_states import NotEditable, ensure_editable, is_editable

    assert not is_editable(current)
    with pytest.raises(NotEditable) as error:
        ensure_editable(current, [])
    assert error.value.allowed == frozenset()

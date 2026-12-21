import re
import uuid
from pathlib import Path

import pytest

from domain.orders import FreightTerms, Incoterm, OrderType, PayerSource
from domain.payer import (
    IncotermPayer,
    PayerBasis,
    PayerNote,
    PayerSide,
    PayerSuggestion,
    PayerWarning,
    apply_derived_payer,
    incoterm_payer,
    suggest_payer,
)

ORDERER = uuid.uuid4()
SHIPPER = uuid.uuid4()
CONSIGNEE = uuid.uuid4()

SELLER_PAYS = (Incoterm.CPT, Incoterm.CIP, Incoterm.DAP, Incoterm.DPU, Incoterm.DDP)
BUYER_PAYS = (Incoterm.EXW, Incoterm.FCA)
SEA_CARRIAGE = (Incoterm.FAS, Incoterm.FOB, Incoterm.CFR, Incoterm.CIF)


def suggest(**changes: object) -> PayerSuggestion:
    args: dict[str, object] = {
        "order_type": OrderType.GOODS,
        "orderer_id": ORDERER,
        "orderer_is_own_company": False,
        "shipper_id": SHIPPER,
        "consignee_id": CONSIGNEE,
        "incoterm": None,
    }
    args.update(changes)
    return suggest_payer(**args)  # type: ignore[arg-type]


# --- the form's copy of the rule (D140)

ORDER_FORM = Path(__file__).parents[2] / "frontend/src/features/orders/orderForm.ts"


def _ts_table(name: str) -> str:
    match = re.search(
        rf"const {name}\b[^=]*=\s*([{{\[].*?[}}\]]);", ORDER_FORM.read_text("utf-8"), re.S
    )
    assert match, f"{name} not found in {ORDER_FORM}"
    return match.group(1)


def test_the_form_shows_the_same_freight_terms_as_the_rule_for_every_incoterm() -> None:
    """The order form derives the freight terms before the save; it must agree with
    `incoterm_payer` on all 11 codes (a code missing from the form's table gives none)."""
    form = dict(re.findall(r"(\w+):\s*\"(\w+)\"", _ts_table("INCOTERM_FREIGHT_TERMS")))
    codes = re.findall(r"\"(\w+)\"", _ts_table("INCOTERMS"))
    assert sorted(codes) == sorted(code.value for code in Incoterm)
    for code in Incoterm:
        payer = incoterm_payer(code)
        assert form.get(code.value) == (payer.freight_terms.value if payer else None), code
    assert set(form) <= {code.value for code in Incoterm}


# --- incoterm_payer: one function for the side and the derived freight terms (D140)


def test_every_incoterm_is_in_exactly_one_group() -> None:
    groups = (SELLER_PAYS, BUYER_PAYS, SEA_CARRIAGE)
    assert sorted(code for group in groups for code in group) == sorted(Incoterm)


@pytest.mark.parametrize("code", SELLER_PAYS)
def test_c_and_d_rules_for_any_mode_are_paid_by_the_seller_prepaid(code: Incoterm) -> None:
    assert incoterm_payer(code) == IncotermPayer(PayerSide.SELLER, FreightTerms.PREPAID)


@pytest.mark.parametrize("code", BUYER_PAYS)
def test_exw_and_fca_are_paid_by_the_buyer_collect(code: Incoterm) -> None:
    assert incoterm_payer(code) == IncotermPayer(PayerSide.BUYER, FreightTerms.COLLECT)


@pytest.mark.parametrize("code", [*SEA_CARRIAGE, None])
def test_sea_carriage_rules_and_no_code_give_no_side(code: Incoterm | None) -> None:
    assert incoterm_payer(code) is None


# --- suggest_payer


@pytest.mark.parametrize("code", SELLER_PAYS)
def test_a_seller_pays_rule_suggests_the_shipper(code: Incoterm) -> None:
    assert suggest(incoterm=code) == PayerSuggestion(
        SHIPPER, PayerBasis.INCOTERM, PayerSource.INCOTERM, code, PayerSide.SELLER
    )


@pytest.mark.parametrize("code", BUYER_PAYS)
def test_a_buyer_pays_rule_suggests_the_consignee(code: Incoterm) -> None:
    assert suggest(incoterm=code) == PayerSuggestion(
        CONSIGNEE, PayerBasis.INCOTERM, PayerSource.INCOTERM, code, PayerSide.BUYER
    )


@pytest.mark.parametrize("code", [*SEA_CARRIAGE, None])
def test_without_a_usable_incoterm_the_orderer_is_suggested_with_a_check(
    code: Incoterm | None,
) -> None:
    """Domestic orders seldom have an Incoterm: they are not all chosen by hand (D140)."""
    note = PayerNote(PayerWarning.ORDERER_CHECK, code.value if code else None)
    assert suggest(incoterm=code) == PayerSuggestion(
        ORDERER, PayerBasis.ORDERER, PayerSource.ORDER_RULE, code, notes=(note,)
    )


@pytest.mark.parametrize(
    ("code", "missing", "changes"),
    [
        (Incoterm.DAP, "shipper", {"shipper_id": None}),
        (Incoterm.FCA, "consignee", {"consignee_id": None}),
    ],
)
def test_nothing_is_suggested_when_the_incoterms_party_is_missing(
    code: Incoterm, missing: str, changes: dict[str, object]
) -> None:
    result = suggest(incoterm=code, **changes)
    assert result.customer_id is None
    assert result.basis is None
    assert result.notes == (PayerNote(PayerWarning.MANUAL_REQUIRED, f"{code.value}:{missing}"),)


def test_the_other_party_may_be_missing() -> None:
    assert suggest(incoterm=Incoterm.DAP, consignee_id=None).customer_id == SHIPPER


def test_an_internal_order_is_paid_by_the_own_company_whatever_the_incoterm() -> None:
    for code in (Incoterm.DAP, Incoterm.EXW, None):
        assert suggest(orderer_is_own_company=True, incoterm=code) == PayerSuggestion(
            ORDERER, PayerBasis.INTERNAL, PayerSource.ORDER_RULE
        )


@pytest.mark.parametrize(
    "order_type", [t for t in OrderType if t is not OrderType.GOODS], ids=lambda t: t.value
)
def test_an_order_without_goods_is_paid_by_the_orderer(order_type: OrderType) -> None:
    assert suggest(order_type=order_type, incoterm=Incoterm.DAP) == PayerSuggestion(
        ORDERER, PayerBasis.ORDER_TYPE, PayerSource.ORDER_RULE
    )


# --- apply_derived_payer


def test_a_manual_payer_stays() -> None:
    other = uuid.uuid4()
    suggestion = suggest(incoterm=Incoterm.DAP)
    assert apply_derived_payer(other, PayerSource.MANUAL, suggestion) == (
        other,
        PayerSource.MANUAL,
    )


@pytest.mark.parametrize("source", [PayerSource.INCOTERM, PayerSource.ORDER_RULE])
def test_a_suggested_payer_follows_the_suggestion_and_its_rule(source: PayerSource) -> None:
    assert apply_derived_payer(ORDERER, source, suggest(incoterm=Incoterm.FCA)) == (
        CONSIGNEE,
        PayerSource.INCOTERM,
    )
    assert apply_derived_payer(SHIPPER, source, suggest()) == (ORDERER, PayerSource.ORDER_RULE)


def test_without_a_suggestion_the_payer_is_cleared() -> None:
    suggestion = suggest(incoterm=Incoterm.DAP, shipper_id=None)
    assert apply_derived_payer(SHIPPER, PayerSource.INCOTERM, suggestion) == (
        None,
        PayerSource.INCOTERM,
    )


def test_a_manual_source_without_a_payer_takes_the_suggestion() -> None:
    assert apply_derived_payer(None, PayerSource.MANUAL, suggest(incoterm=Incoterm.DAP)) == (
        SHIPPER,
        PayerSource.INCOTERM,
    )

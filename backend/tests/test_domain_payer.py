import uuid

import pytest

from domain.orders import FreightTerms, Incoterm, OrderType, PayerSource
from domain.payer import (
    PayerBasis,
    PayerNote,
    PayerSuggestion,
    PayerWarning,
    apply_derived_payer,
    suggest_payer,
)

ORDERER = uuid.uuid4()
SHIPPER = uuid.uuid4()
CONSIGNEE = uuid.uuid4()


def suggest(**changes: object) -> PayerSuggestion:
    args: dict[str, object] = {
        "order_type": OrderType.GOODS,
        "orderer_id": ORDERER,
        "orderer_is_own_company": False,
        "shipper_id": SHIPPER,
        "consignee_id": CONSIGNEE,
        "freight_terms": None,
        "incoterms": None,
    }
    args.update(changes)
    return suggest_payer(**args)  # type: ignore[arg-type]


def test_prepaid_is_paid_by_the_shipper_and_collect_by_the_consignee() -> None:
    assert suggest(freight_terms=FreightTerms.PREPAID) == PayerSuggestion(
        SHIPPER, PayerBasis.FREIGHT_TERMS
    )
    assert suggest(freight_terms=FreightTerms.COLLECT) == PayerSuggestion(
        CONSIGNEE, PayerBasis.FREIGHT_TERMS
    )


@pytest.mark.parametrize(
    "incoterm",
    [
        Incoterm.CFR,
        Incoterm.CIF,
        Incoterm.CPT,
        Incoterm.CIP,
        Incoterm.DAP,
        Incoterm.DPU,
        Incoterm.DDP,
    ],
)
def test_seller_pays_under_the_c_and_d_rules(incoterm: Incoterm) -> None:
    assert suggest(incoterms=incoterm) == PayerSuggestion(
        SHIPPER,
        PayerBasis.INCOTERMS,
        (PayerNote(PayerWarning.INCOTERMS_CHECK_LEG, incoterm.value),),
    )


@pytest.mark.parametrize("incoterm", [Incoterm.EXW, Incoterm.FCA, Incoterm.FAS, Incoterm.FOB])
def test_buyer_pays_under_the_e_and_f_rules(incoterm: Incoterm) -> None:
    assert suggest(incoterms=incoterm) == PayerSuggestion(
        CONSIGNEE,
        PayerBasis.INCOTERMS,
        (PayerNote(PayerWarning.INCOTERMS_CHECK_LEG, incoterm.value),),
    )


def test_freight_terms_win_over_incoterms() -> None:
    result = suggest(freight_terms=FreightTerms.COLLECT, incoterms=Incoterm.DAP)
    assert result == PayerSuggestion(CONSIGNEE, PayerBasis.FREIGHT_TERMS)  # and no warning


def test_without_terms_the_orderer_pays() -> None:
    assert suggest() == PayerSuggestion(ORDERER, PayerBasis.ORDERER)


def test_a_missing_party_falls_back_to_the_orderer_with_a_warning() -> None:
    assert suggest(freight_terms=FreightTerms.PREPAID, shipper_id=None) == PayerSuggestion(
        ORDERER,
        PayerBasis.ORDERER_FALLBACK,
        (PayerNote(PayerWarning.FALLBACK, "freight_terms:shipper"),),
    )
    assert suggest(freight_terms=FreightTerms.COLLECT, consignee_id=None) == PayerSuggestion(
        ORDERER,
        PayerBasis.ORDERER_FALLBACK,
        (PayerNote(PayerWarning.FALLBACK, "freight_terms:consignee"),),
    )


def test_an_incoterms_fallback_carries_both_warnings() -> None:
    result = suggest(incoterms=Incoterm.EXW, consignee_id=None)
    assert result == PayerSuggestion(
        ORDERER,
        PayerBasis.ORDERER_FALLBACK,
        (
            PayerNote(PayerWarning.INCOTERMS_CHECK_LEG, "EXW"),
            PayerNote(PayerWarning.FALLBACK, "incoterms:consignee"),
        ),
    )


def test_an_internal_order_is_paid_by_the_own_company() -> None:
    result = suggest(orderer_is_own_company=True, freight_terms=FreightTerms.COLLECT)
    assert result == PayerSuggestion(ORDERER, PayerBasis.INTERNAL)


@pytest.mark.parametrize("order_type", [t for t in OrderType if t is not OrderType.GOODS])
def test_an_external_customer_pays_an_order_that_is_not_goods(order_type: OrderType) -> None:
    result = suggest(order_type=order_type, freight_terms=FreightTerms.COLLECT)
    assert result == PayerSuggestion(ORDERER, PayerBasis.ORDERER)


@pytest.mark.parametrize("order_type", list(OrderType))
def test_an_internal_order_of_any_type_is_internal(order_type: OrderType) -> None:
    result = suggest(order_type=order_type, orderer_is_own_company=True)
    assert result == PayerSuggestion(ORDERER, PayerBasis.INTERNAL)


def test_a_manual_payer_stays_and_a_derived_one_follows() -> None:
    manual_payer = uuid.uuid4()
    suggestion = PayerSuggestion(SHIPPER, PayerBasis.FREIGHT_TERMS)
    assert apply_derived_payer(manual_payer, PayerSource.MANUAL, suggestion) == (
        manual_payer,
        PayerSource.MANUAL,
    )
    assert apply_derived_payer(manual_payer, PayerSource.DERIVED, suggestion) == (
        SHIPPER,
        PayerSource.DERIVED,
    )
    assert apply_derived_payer(None, PayerSource.DERIVED, suggestion) == (
        SHIPPER,
        PayerSource.DERIVED,
    )
    # "manual" with no payer left is nothing to keep
    assert apply_derived_payer(None, PayerSource.MANUAL, suggestion) == (
        SHIPPER,
        PayerSource.DERIVED,
    )

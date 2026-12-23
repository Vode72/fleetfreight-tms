import re
import uuid
from pathlib import Path

import pytest

from domain.orders import FreightTerms, Incoterm, OrderType, PackageType, PayerSource
from domain.payer import (
    IncotermPayer,
    PayerBasis,
    PayerNote,
    PayerSide,
    PayerSuggestion,
    PayerWarning,
    apply_derived_payer,
    carries_freight_terms,
    freight_terms_for,
    incoterm_payer,
    party_paid_for,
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
        rf"const {name}\b[^=]*=\s*([{{\[].*?[}}\]])(?: as const)?;",
        ORDER_FORM.read_text("utf-8"),
        re.S,
    )
    assert match, f"{name} not found in {ORDER_FORM}"
    return match.group(1)


def test_the_form_offers_the_package_types_of_the_list() -> None:
    codes = re.findall(r"\"(\w+)\"", _ts_table("PACKAGE_TYPES"))
    assert codes == [package.value for package in PackageType]


def test_the_form_predicts_the_same_paying_side_as_the_rule_for_every_incoterm() -> None:
    """The order form shows the freight terms before the save from the side an Incoterm makes
    pay; it must agree with `incoterm_payer` on all 11 codes (a code missing from the form's
    table gives no side)."""
    form = dict(re.findall(r"(\w+):\s*\"(\w+)\"", _ts_table("INCOTERM_PAYER_SIDE")))
    codes = re.findall(r"\"(\w+)\"", _ts_table("INCOTERMS"))
    assert sorted(codes) == sorted(code.value for code in Incoterm)
    for code in Incoterm:
        payer = incoterm_payer(code)
        assert form.get(code.value) == (payer.side.value if payer else None), code
    assert set(form) <= {code.value for code in Incoterm}


# --- freight_terms_for: the freight terms follow the final payer (D140, 21.12.2026)


def test_the_freight_terms_follow_the_payer() -> None:
    other = uuid.uuid4()
    assert freight_terms_for(SHIPPER, SHIPPER, CONSIGNEE) is FreightTerms.PREPAID
    assert freight_terms_for(CONSIGNEE, SHIPPER, CONSIGNEE) is FreightTerms.COLLECT
    assert freight_terms_for(other, SHIPPER, CONSIGNEE) is FreightTerms.THIRD_PARTY
    assert freight_terms_for(None, SHIPPER, CONSIGNEE) is None
    # PR #69's open points (21.12.2026): with a party missing, a payer that is the other party
    # still gives its terms, any other payer none (it may be the missing party)
    assert freight_terms_for(SHIPPER, SHIPPER, None) is FreightTerms.PREPAID
    assert freight_terms_for(CONSIGNEE, None, CONSIGNEE) is FreightTerms.COLLECT
    assert freight_terms_for(other, SHIPPER, None) is None
    assert freight_terms_for(other, None, CONSIGNEE) is None
    assert freight_terms_for(other, None, None) is None
    # a shipper that is also the consignee pays prepaid
    assert freight_terms_for(SHIPPER, SHIPPER, SHIPPER) is FreightTerms.PREPAID


def test_freight_terms_belong_to_a_goods_carriage_for_an_outside_customer() -> None:
    assert carries_freight_terms(suggest(incoterm=Incoterm.DAP))
    assert carries_freight_terms(suggest())
    assert not carries_freight_terms(suggest(orderer_is_own_company=True))
    assert not carries_freight_terms(suggest(order_type=OrderType.WASHING))


# The freight terms before 21.12.2026, read straight from the Incoterm.
OLD_FREIGHT_TERMS = {
    Incoterm.CPT: FreightTerms.PREPAID,
    Incoterm.CIP: FreightTerms.PREPAID,
    Incoterm.DAP: FreightTerms.PREPAID,
    Incoterm.DPU: FreightTerms.PREPAID,
    Incoterm.DDP: FreightTerms.PREPAID,
    Incoterm.EXW: FreightTerms.COLLECT,
    Incoterm.FCA: FreightTerms.COLLECT,
}


@pytest.mark.parametrize("code", [*SELLER_PAYS, *BUYER_PAYS])
def test_a_payer_that_follows_the_incoterm_gives_the_same_freight_terms_as_before(
    code: Incoterm,
) -> None:
    """The 7 codes with a paying side: without a manual payer nothing changes (21.12.2026)."""
    payer = suggest(incoterm=code).customer_id
    assert freight_terms_for(payer, SHIPPER, CONSIGNEE) is OLD_FREIGHT_TERMS[code]


@pytest.mark.parametrize("code", SEA_CARRIAGE)
@pytest.mark.parametrize(
    ("orderer", "expected"),
    [
        (SHIPPER, FreightTerms.PREPAID),
        (CONSIGNEE, FreightTerms.COLLECT),
        (ORDERER, FreightTerms.THIRD_PARTY),
    ],
)
def test_a_sea_rule_gives_the_freight_terms_of_the_suggested_orderer(
    code: Incoterm, orderer: uuid.UUID, expected: FreightTerms
) -> None:
    """The 4 sea rules give no side: the orderer is suggested and the terms follow it."""
    payer = suggest(incoterm=code, orderer_id=orderer).customer_id
    assert freight_terms_for(payer, SHIPPER, CONSIGNEE) is expected


# --- incoterm_payer: the side that pays the main carriage (D140)


def test_every_incoterm_is_in_exactly_one_group() -> None:
    groups = (SELLER_PAYS, BUYER_PAYS, SEA_CARRIAGE)
    assert sorted(code for group in groups for code in group) == sorted(Incoterm)


@pytest.mark.parametrize("code", SELLER_PAYS)
def test_c_and_d_rules_for_any_mode_are_paid_by_the_seller_prepaid(code: Incoterm) -> None:
    assert incoterm_payer(code) == IncotermPayer(PayerSide.SELLER)


@pytest.mark.parametrize("code", BUYER_PAYS)
def test_exw_and_fca_are_paid_by_the_buyer_collect(code: Incoterm) -> None:
    assert incoterm_payer(code) == IncotermPayer(PayerSide.BUYER)


@pytest.mark.parametrize("code", [*SEA_CARRIAGE, None])
def test_sea_carriage_rules_and_no_code_give_no_side(code: Incoterm | None) -> None:
    assert incoterm_payer(code) is None


# --- suggest_payer


@pytest.mark.parametrize("code", SELLER_PAYS)
def test_a_seller_pays_rule_suggests_the_shipper(code: Incoterm) -> None:
    assert suggest(incoterm=code, orderer_id=SHIPPER) == PayerSuggestion(
        SHIPPER, PayerBasis.INCOTERM, PayerSource.INCOTERM, code, PayerSide.SELLER
    )


@pytest.mark.parametrize("code", BUYER_PAYS)
def test_a_buyer_pays_rule_suggests_the_consignee(code: Incoterm) -> None:
    assert suggest(incoterm=code, orderer_id=CONSIGNEE) == PayerSuggestion(
        CONSIGNEE, PayerBasis.INCOTERM, PayerSource.INCOTERM, code, PayerSide.BUYER
    )


@pytest.mark.parametrize("code", [*SELLER_PAYS, *BUYER_PAYS])
def test_a_third_party_orderer_is_checked_with_a_usable_incoterm_too(code: Incoterm) -> None:
    """PR #69's open points (21.12.2026): a forwarder orders, the Incoterm's party is still
    suggested, and the payer is to be checked (no detail: the suggestion names the side)."""
    result = suggest(incoterm=code)
    assert result.customer_id == (SHIPPER if code in SELLER_PAYS else CONSIGNEE)
    assert result.basis is PayerBasis.INCOTERM
    assert result.notes == (PayerNote(PayerWarning.ORDERER_CHECK),)


@pytest.mark.parametrize("code", [*SELLER_PAYS, *BUYER_PAYS, *SEA_CARRIAGE, None])
@pytest.mark.parametrize(
    "changes",
    [{"shipper_id": None}, {"consignee_id": None}, {"shipper_id": None, "consignee_id": None}],
)
def test_with_a_party_missing_a_third_party_orderer_is_not_checked(
    code: Incoterm | None, changes: dict[str, object]
) -> None:
    """The payer's relation to the parties cannot be told: no check (21.12.2026)."""
    notes = suggest(incoterm=code, **changes).notes
    assert all(note.warning is not PayerWarning.ORDERER_CHECK for note in notes)


@pytest.mark.parametrize("code", [*SEA_CARRIAGE, None])
def test_without_a_usable_incoterm_a_third_party_orderer_is_suggested_with_a_check(
    code: Incoterm | None,
) -> None:
    """Domestic orders seldom have an Incoterm: they are not all chosen by hand (D140). The
    orderer here is neither the shipper nor the consignee, so it is to be checked."""
    note = PayerNote(PayerWarning.ORDERER_CHECK, code.value if code else None)
    assert suggest(incoterm=code) == PayerSuggestion(
        ORDERER, PayerBasis.ORDERER, PayerSource.ORDER_RULE, code, notes=(note,)
    )


@pytest.mark.parametrize("code", [*SEA_CARRIAGE, None])
@pytest.mark.parametrize("party", ["shipper_id", "consignee_id"])
def test_an_orderer_that_is_the_shipper_or_consignee_needs_no_check(
    code: Incoterm | None, party: str
) -> None:
    """21.12.2026: the check is only for a third party orderer."""
    assert suggest(incoterm=code, **{party: ORDERER}) == PayerSuggestion(
        ORDERER, PayerBasis.ORDERER, PayerSource.ORDER_RULE, code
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


# --- D142: the party's paying company, one step

GROUP = uuid.uuid4()
PARENT = uuid.uuid4()


def test_the_partys_paying_company_is_suggested_and_the_terms_follow_the_party() -> None:
    seller = suggest(incoterm=Incoterm.DAP, invoiced_to={SHIPPER: GROUP})
    assert (seller.customer_id, seller.party_id) == (GROUP, SHIPPER)
    assert (seller.basis, seller.side) == (PayerBasis.INCOTERM, PayerSide.SELLER)
    buyer = suggest(incoterm=Incoterm.FCA, invoiced_to={CONSIGNEE: GROUP})
    assert (buyer.customer_id, buyer.party_id) == (GROUP, CONSIGNEE)
    orderer = suggest(orderer_id=SHIPPER, invoiced_to={SHIPPER: GROUP})
    assert (orderer.customer_id, orderer.party_id) == (GROUP, SHIPPER)
    assert freight_terms_for(GROUP, SHIPPER, CONSIGNEE, SHIPPER) is FreightTerms.PREPAID
    assert freight_terms_for(GROUP, SHIPPER, CONSIGNEE, CONSIGNEE) is FreightTerms.COLLECT
    # without the party (an order from before D142) the terms read as they did
    assert freight_terms_for(GROUP, SHIPPER, CONSIGNEE) is FreightTerms.THIRD_PARTY


def test_only_one_step_is_taken_and_only_for_the_paying_party() -> None:
    chain = {SHIPPER: GROUP, GROUP: PARENT}
    assert suggest(incoterm=Incoterm.DAP, invoiced_to=chain).customer_id == GROUP
    other = suggest(incoterm=Incoterm.DAP, invoiced_to={CONSIGNEE: GROUP})
    assert (other.customer_id, other.party_id) == (SHIPPER, None)
    itself = suggest(incoterm=Incoterm.DAP, invoiced_to={SHIPPER: SHIPPER})
    assert (itself.customer_id, itself.party_id) == (SHIPPER, None)


def test_an_internal_order_has_no_paying_company() -> None:
    own = suggest(orderer_is_own_company=True, invoiced_to={ORDERER: GROUP})
    assert (own.customer_id, own.party_id, own.basis) == (ORDERER, None, PayerBasis.INTERNAL)


def paid_for(payer: uuid.UUID | None, companies: dict[uuid.UUID, uuid.UUID], **changes: object):  # type: ignore[no-untyped-def]
    return party_paid_for(
        payer,
        suggest(invoiced_to=companies, **changes),
        shipper_id=SHIPPER,
        consignee_id=CONSIGNEE,
        orderer_id=ORDERER,
        invoiced_to=companies,
    )


def test_a_manual_payer_that_is_a_partys_company_pays_for_that_party() -> None:
    dap = {"incoterm": Incoterm.DAP}
    assert paid_for(GROUP, {SHIPPER: GROUP}, **dap) == SHIPPER
    assert paid_for(GROUP, {CONSIGNEE: GROUP}, **dap) == CONSIGNEE
    # one company for both: the side the Incoterm names
    both = {SHIPPER: GROUP, CONSIGNEE: GROUP}
    assert paid_for(GROUP, both, **dap) == SHIPPER
    assert paid_for(GROUP, both, incoterm=Incoterm.FCA) == CONSIGNEE
    assert paid_for(PARENT, both, **dap) is None  # a true third party
    assert paid_for(None, both, **dap) is None


def test_a_manual_payer_that_is_a_party_pays_for_itself() -> None:
    assert paid_for(CONSIGNEE, {SHIPPER: CONSIGNEE}, incoterm=Incoterm.DAP) is None
    assert paid_for(SHIPPER, {SHIPPER: GROUP}, incoterm=Incoterm.DAP) is None


def test_an_orderer_that_is_a_partys_paying_company_pays_for_that_party() -> None:
    """The group company books the carriage itself: prepaid for its shipper, not a third party."""
    for party, terms in ((SHIPPER, FreightTerms.PREPAID), (CONSIGNEE, FreightTerms.COLLECT)):
        companies = {party: ORDERER}
        suggested = suggest(invoiced_to=companies)
        assert (suggested.customer_id, suggested.party_id) == (ORDERER, party)
        assert suggested.basis is PayerBasis.ORDERER
        assert freight_terms_for(ORDERER, SHIPPER, CONSIGNEE, suggested.party_id) is terms
        assert paid_for(ORDERER, companies) == party  # the same payer chosen by hand
    # an orderer that pays for nobody is a third party, as before
    assert suggest(invoiced_to={}).party_id is None

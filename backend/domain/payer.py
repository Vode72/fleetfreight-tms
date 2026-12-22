"""The default freight payer of an order (D54, D130, D136, D140, D142). Pure domain module.

The delivery term (Incoterms) is what the order stores. The freight terms are derived from the
final payer and never stored (D140, refined 21.12.2026, `freight_terms_for`): the shipper pays
-> prepaid, the consignee pays -> collect, anyone else -> third party when both parties are on
the order (else none: the payer may be the missing party). The payer
(`payer_customer_id`) is suggested from the order and the Incoterm, and the dispatcher may
override it. `payer_source` tells which rule the stored payer follows (`incoterm` /
`order_rule`) or that it was set by hand (`manual`); a manual change goes to the audit log like
any field change (D129).

Rules, in this order:
1. An internal order (the ordering customer is the own company) is paid by the own company
   (D54): `order_rule`.
2. Any other order that is not a goods order (washing, maintenance and the like) is paid by the
   ordering external customer, which has no shipper or consignee to bill: `order_rule`.
3. A goods order whose Incoterm names the side that pays the main carriage (`incoterm_payer`):
   the seller under CPT, CIP, DAP, DPU and DDP (the shipper pays, prepaid), the buyer under EXW
   and FCA (the consignee pays, collect): `incoterm`. The shipper is the seller's side and the
   consignee the buyer's side. Pre- and on-carriage legs may fall to the other party; the
   suggestion names the main carriage only.
4. A goods order without a usable Incoterm (none, typical at home, or a rule for sea carriage:
   FAS, FOB, CFR, CIF, which says nothing of the road leg) is paid by the ordering customer:
   `order_rule`.

A customer may be invoiced to another company of its group (`customers.invoice_customer_id`,
D142): rules 2-4 name the party, and the party's paying company then becomes the payer. One step
only, never a chain; an internal order (rule 1) has no such step. The party is kept on the order
(`payer_party_customer_id`, None when the payer pays for itself), so that the freight terms
follow the party: a group company paying for the shipper is prepaid, not a third party. A payer
chosen by hand that is the paying company of one of the order's parties gets the party the same
way (`party_paid_for`). Stored, so that a later change of the customer card does not alter orders.

On a goods order with both the shipper and the consignee, an orderer that is neither (a third
party, e.g. a forwarder) gets the warning `ORDERER_CHECK`, a usable Incoterm or not (PR #69's
open points, 21.12.2026). With either party missing the payer's relation to them cannot be told,
so there is no warning.

When the party an Incoterm points at is not on the order, nothing is suggested and the warning
`MANUAL_REQUIRED` (detail `<incoterm>:<missing party>`) asks the dispatcher to choose the payer.
A suggestion is accepted as it is (D130: "ehdotus kelpaa"); it never overrides a manual payer
(`apply_derived_payer`). The warnings reach the dispatcher as order validation findings.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum

from domain.orders import FreightTerms, Incoterm, OrderType, PayerSource


class PayerSide(StrEnum):
    """Who pays the main carriage under an Incoterm."""

    SELLER = "seller"
    BUYER = "buyer"


@dataclass(frozen=True)
class IncotermPayer:
    side: PayerSide


_SELLER_PAYS = frozenset({Incoterm.CPT, Incoterm.CIP, Incoterm.DAP, Incoterm.DPU, Incoterm.DDP})
_BUYER_PAYS = frozenset({Incoterm.EXW, Incoterm.FCA})


def incoterm_payer(code: Incoterm | None) -> IncotermPayer | None:
    """The side that pays the main carriage, or None when the Incoterm says nothing of the road
    leg (FAS, FOB, CFR, CIF) or there is none."""
    if code in _SELLER_PAYS:
        return IncotermPayer(PayerSide.SELLER)
    if code in _BUYER_PAYS:
        return IncotermPayer(PayerSide.BUYER)
    return None


def carries_freight_terms(suggestion: PayerSuggestion) -> bool:
    """Freight terms belong to a goods carriage for an outside customer: an internal order
    (rule 1) and an order without goods (rule 2) have none (D140, 21.12.2026)."""
    return suggestion.basis not in (PayerBasis.INTERNAL, PayerBasis.ORDER_TYPE)


def freight_terms_for(
    payer_id: uuid.UUID | None,
    shipper_id: uuid.UUID | None,
    consignee_id: uuid.UUID | None,
    party_id: uuid.UUID | None = None,
) -> FreightTerms | None:
    """The freight terms the final payer gives (D140, 21.12.2026): the shipper pays -> prepaid,
    the consignee pays -> collect, anyone else -> third party, but only when both parties are
    on the order: with one missing the payer may be it, so the terms are None. None without a
    payer. A shipper that is also the consignee pays prepaid. `party_id` is the party the payer
    pays for (D142): the terms are then the party's."""
    if payer_id is None:
        return None
    payer_id = party_id or payer_id
    if payer_id == shipper_id:
        return FreightTerms.PREPAID
    if payer_id == consignee_id:
        return FreightTerms.COLLECT
    if shipper_id is None or consignee_id is None:
        return None
    return FreightTerms.THIRD_PARTY


class PayerBasis(StrEnum):
    INTERNAL = "internal"
    ORDER_TYPE = "order_type"
    INCOTERM = "incoterm"
    ORDERER = "orderer"


class PayerWarning(StrEnum):
    # The orderer is neither the shipper nor the consignee (both on the order): check the payer.
    # Detail: the Incoterm when it is a sea carriage rule (the orderer is suggested), else None.
    ORDERER_CHECK = "orderer_check"
    # Nothing is suggested: the Incoterm's party is not on the order. Detail
    # `<incoterm>:<missing party>`, e.g. `DAP:shipper`.
    MANUAL_REQUIRED = "manual_required"


@dataclass(frozen=True)
class PayerNote:
    warning: PayerWarning
    detail: str | None = None


@dataclass(frozen=True)
class PayerSuggestion:
    """The suggested payer, or none (`customer_id` None) when the dispatcher must choose.
    `party_id` is the party a paying company pays for; None when the payer pays for itself."""

    customer_id: uuid.UUID | None
    basis: PayerBasis | None
    # The `payer_source` a payer that follows this suggestion is stored with.
    source: PayerSource
    incoterm: Incoterm | None = None
    side: PayerSide | None = None
    notes: tuple[PayerNote, ...] = ()
    party_id: uuid.UUID | None = None


# Customer -> the company its freight is invoiced to (D142).
InvoicedTo = Mapping[uuid.UUID, uuid.UUID]


def suggest_payer(
    *,
    order_type: OrderType,
    orderer_id: uuid.UUID,
    orderer_is_own_company: bool,
    shipper_id: uuid.UUID | None,
    consignee_id: uuid.UUID | None,
    incoterm: Incoterm | None,
    invoiced_to: InvoicedTo | None = None,
) -> PayerSuggestion:
    """The party the rules name, then its paying company from `invoiced_to` (one step, D142)."""
    suggestion = _suggest_party(
        order_type=order_type,
        orderer_id=orderer_id,
        orderer_is_own_company=orderer_is_own_company,
        shipper_id=shipper_id,
        consignee_id=consignee_id,
        incoterm=incoterm,
    )
    party = suggestion.customer_id
    if party is None or suggestion.basis is PayerBasis.INTERNAL:
        return suggestion
    companies = invoiced_to or {}
    company = companies.get(party)
    if company is not None and company != party:
        return replace(suggestion, customer_id=company, party_id=party)
    # The orderer pays and is itself the paying company of the shipper or the consignee.
    paid_for = party_paid_for(
        party,
        suggestion,
        shipper_id=shipper_id,
        consignee_id=consignee_id,
        orderer_id=orderer_id,
        invoiced_to=companies,
    )
    return replace(suggestion, party_id=paid_for)


def party_paid_for(
    payer_id: uuid.UUID | None,
    suggestion: PayerSuggestion,
    *,
    shipper_id: uuid.UUID | None,
    consignee_id: uuid.UUID | None,
    orderer_id: uuid.UUID,
    invoiced_to: InvoicedTo,
) -> uuid.UUID | None:
    """The party a payer pays for (D142): None when the payer is the shipper or the consignee
    itself or pays for no party. An orderer that is neither may be their paying company (a group
    company that books for its subsidiary). The party the rules name comes first, so that a
    company paying for both the shipper and the consignee gets the side the Incoterm names."""
    if payer_id is None or suggestion.basis is PayerBasis.INTERNAL:
        return None
    named = suggestion.party_id or suggestion.customer_id
    if payer_id in (shipper_id, consignee_id):
        return None
    for party in (named, shipper_id, consignee_id, orderer_id):
        if party is not None and party != payer_id and invoiced_to.get(party) == payer_id:
            return party
    return None


def _suggest_party(
    *,
    order_type: OrderType,
    orderer_id: uuid.UUID,
    orderer_is_own_company: bool,
    shipper_id: uuid.UUID | None,
    consignee_id: uuid.UUID | None,
    incoterm: Incoterm | None,
) -> PayerSuggestion:
    rule = PayerSource.ORDER_RULE
    if orderer_is_own_company:
        return PayerSuggestion(orderer_id, PayerBasis.INTERNAL, rule)
    if order_type is not OrderType.GOODS:
        return PayerSuggestion(orderer_id, PayerBasis.ORDER_TYPE, rule)

    payer = incoterm_payer(incoterm)
    third_party = (
        shipper_id is not None
        and consignee_id is not None
        and orderer_id not in (shipper_id, consignee_id)
    )
    if payer is None:
        detail = incoterm.value if incoterm is not None else None
        notes = (PayerNote(PayerWarning.ORDERER_CHECK, detail),) if third_party else ()
        return PayerSuggestion(orderer_id, PayerBasis.ORDERER, rule, incoterm, notes=notes)

    assert incoterm is not None  # incoterm_payer gives a side only for a code
    seller = payer.side is PayerSide.SELLER
    party = shipper_id if seller else consignee_id
    if party is None:
        missing = "shipper" if seller else "consignee"
        note = PayerNote(PayerWarning.MANUAL_REQUIRED, f"{incoterm.value}:{missing}")
        return PayerSuggestion(
            None, None, PayerSource.INCOTERM, incoterm, payer.side, notes=(note,)
        )
    notes = (PayerNote(PayerWarning.ORDERER_CHECK),) if third_party else ()
    return PayerSuggestion(
        party, PayerBasis.INCOTERM, PayerSource.INCOTERM, incoterm, payer.side, notes=notes
    )


def apply_derived_payer(
    current_payer_id: uuid.UUID | None,
    current_source: PayerSource,
    suggestion: PayerSuggestion,
) -> tuple[uuid.UUID | None, PayerSource]:
    """The payer to store after what it follows changed.

    A manual payer stays; any other follows the suggestion, and without one it is cleared (the
    confirmation then asks for a payer). Returns the payer and its source.
    """
    if current_source is PayerSource.MANUAL and current_payer_id is not None:
        return current_payer_id, PayerSource.MANUAL
    return suggestion.customer_id, suggestion.source

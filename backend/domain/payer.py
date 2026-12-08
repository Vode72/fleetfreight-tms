"""The default freight payer of an order (D54, D130). Pure domain module.

The payer (`payer_customer_id`) is derived from the freight terms on the transport document
(prepaid / collect, T44) and the Incoterms rule (T54), and the dispatcher may override it. The
choice is marked in `payer_source` (derived / manual) and a manual change goes to the audit log.

Rules, in this order (D133):
1. An internal order (the ordering customer is the own company) is paid by the own company (D54).
2. Any other order that is not a goods order (washing, maintenance and the like) is paid by the
   ordering external customer: it has no shipper or consignee to bill.
3. Freight terms decide when they are given: prepaid -> the shipper pays, collect -> the
   consignee pays.
4. Else the Incoterms rule: the seller pays the carriage under the C and D rules (CFR, CIF, CPT,
   CIP, DAP, DPU, DDP), the buyer under the E and F rules (EXW, FCA, FAS, FOB). The shipper is
   the seller's side and the consignee the buyer's side. The rules only name who pays the main
   carriage; pre- and on-carriage legs can fall to the other party (e.g. FOB/FCA pre-carriage is
   paid by the seller, CIF/CPT on-carriage by the buyer; to be checked against the Incoterms
   2020 text). So this basis always carries the warning `CHECK_LEG`.
5. With neither, the ordering customer pays.

When the party a rule points at is not on the order (no shipper or no consignee given), the
ordering customer is suggested instead, the basis is `ORDERER_FALLBACK` and the suggestion
carries the warning `FALLBACK` with the rule and the missing party as its detail. A suggestion is
accepted as it is (D130: "ehdotus kelpaa"); it never overrides a manual payer
(`apply_derived_payer`). The warnings reach the dispatcher as order validation findings.
"""

import uuid
from dataclasses import dataclass
from enum import StrEnum

from domain.orders import FreightTerms, Incoterm, OrderType, PayerSource

_SELLER_PAYS = frozenset(
    {
        Incoterm.CFR,
        Incoterm.CIF,
        Incoterm.CPT,
        Incoterm.CIP,
        Incoterm.DAP,
        Incoterm.DPU,
        Incoterm.DDP,
    }
)


class PayerBasis(StrEnum):
    INTERNAL = "internal"
    FREIGHT_TERMS = "freight_terms"
    INCOTERMS = "incoterms"
    ORDERER = "orderer"
    # The rule pointed at the shipper or consignee, but the order has none: the orderer instead.
    ORDERER_FALLBACK = "orderer_fallback"


class PayerWarning(StrEnum):
    # The rule's party is missing from the order: the orderer is suggested; detail
    # `<rule>:<missing party>`, e.g. `freight_terms:consignee`.
    FALLBACK = "fallback"
    # The Incoterms rule names who pays the main carriage only: check which leg the payer covers;
    # detail is the Incoterms rule.
    INCOTERMS_CHECK_LEG = "incoterms_check_leg"


@dataclass(frozen=True)
class PayerNote:
    warning: PayerWarning
    detail: str | None = None


@dataclass(frozen=True)
class PayerSuggestion:
    customer_id: uuid.UUID
    basis: PayerBasis
    notes: tuple[PayerNote, ...] = ()


def suggest_payer(
    *,
    order_type: OrderType,
    orderer_id: uuid.UUID,
    orderer_is_own_company: bool,
    shipper_id: uuid.UUID | None,
    consignee_id: uuid.UUID | None,
    freight_terms: FreightTerms | None,
    incoterms: Incoterm | None,
) -> PayerSuggestion:
    if orderer_is_own_company:
        return PayerSuggestion(orderer_id, PayerBasis.INTERNAL)
    if order_type is not OrderType.GOODS:
        return PayerSuggestion(orderer_id, PayerBasis.ORDERER)

    shipper_pays: bool | None
    notes: list[PayerNote] = []
    if freight_terms is not None:
        shipper_pays = freight_terms is FreightTerms.PREPAID
        basis = PayerBasis.FREIGHT_TERMS
        rule = "freight_terms"
    elif incoterms is not None:
        shipper_pays = incoterms in _SELLER_PAYS
        basis = PayerBasis.INCOTERMS
        rule = "incoterms"
        notes.append(PayerNote(PayerWarning.INCOTERMS_CHECK_LEG, incoterms.value))
    else:
        return PayerSuggestion(orderer_id, PayerBasis.ORDERER)

    party = shipper_id if shipper_pays else consignee_id
    if party is None:
        missing = "shipper" if shipper_pays else "consignee"
        notes.append(PayerNote(PayerWarning.FALLBACK, f"{rule}:{missing}"))
        return PayerSuggestion(orderer_id, PayerBasis.ORDERER_FALLBACK, tuple(notes))
    return PayerSuggestion(party, basis, tuple(notes))


def apply_derived_payer(
    current_payer_id: uuid.UUID | None,
    current_source: PayerSource,
    suggestion: PayerSuggestion,
) -> tuple[uuid.UUID, PayerSource]:
    """The payer to store after the terms or parties changed.

    A manual payer stays; a derived one follows the suggestion. Returns the payer and its source.
    """
    if current_source is PayerSource.MANUAL and current_payer_id is not None:
        return current_payer_id, PayerSource.MANUAL
    return suggestion.customer_id, PayerSource.DERIVED

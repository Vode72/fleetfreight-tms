"""The default freight payer of an order (D54, D130). Pure domain module.

The payer (`payer_customer_id`) is derived from the freight terms on the transport document
(prepaid / collect, T44) and the Incoterms rule (T54), and the dispatcher may override it. The
choice is marked in `payer_source` (derived / manual) and a manual change goes to the audit log.

Rules, in this order:
1. An internal order (the ordering customer is the own company) is paid by the own company (D54).
   So is every order that is not a goods order: washing, maintenance and the like have no
   shipper or consignee to bill.
2. Freight terms decide when they are given: prepaid -> the shipper pays, collect -> the
   consignee pays.
3. Else the Incoterms rule: the seller pays the carriage under the C and D rules (CFR, CIF, CPT,
   CIP, DAP, DPU, DDP), the buyer under the E and F rules (EXW, FCA, FAS, FOB). The shipper is
   the seller's side and the consignee the buyer's side.
4. With neither, the ordering customer pays.

When the party a rule points at is not on the order (no shipper or no consignee given), the
ordering customer is suggested instead and the basis says so. A suggestion is accepted as it is
(D130: "ehdotus kelpaa"); it never overrides a manual payer (`apply_derived_payer`).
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


@dataclass(frozen=True)
class PayerSuggestion:
    customer_id: uuid.UUID
    basis: PayerBasis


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
    if orderer_is_own_company or order_type is not OrderType.GOODS:
        return PayerSuggestion(orderer_id, PayerBasis.INTERNAL)

    shipper_pays: bool | None
    if freight_terms is not None:
        shipper_pays = freight_terms is FreightTerms.PREPAID
        basis = PayerBasis.FREIGHT_TERMS
    elif incoterms is not None:
        shipper_pays = incoterms in _SELLER_PAYS
        basis = PayerBasis.INCOTERMS
    else:
        return PayerSuggestion(orderer_id, PayerBasis.ORDERER)

    party = shipper_id if shipper_pays else consignee_id
    if party is None:
        return PayerSuggestion(orderer_id, PayerBasis.ORDERER_FALLBACK)
    return PayerSuggestion(party, basis)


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

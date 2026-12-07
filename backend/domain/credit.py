"""Customer credit (D122). Pure domain module.

The available credit is derived, never stored: limit - open invoices - uninvoiced orders. Amounts
are integer cents (D28). A customer without a limit (NULL) has no credit check at all.

When the limit is exceeded the system sets a credit hold (D117: `source = system`,
`category = credit`); releasing it is always an admin's decision (rule 8). The hold itself is
written in 2C-2, when `holds` and the orders exist; this module only computes.
"""


def available_credit_cents(
    credit_limit_cents: int | None, open_invoices_cents: int, uninvoiced_orders_cents: int
) -> int | None:
    """What is left of the limit; negative when it is exceeded, None when there is no limit."""
    if credit_limit_cents is not None and credit_limit_cents < 0:
        raise ValueError("credit limit must not be negative")
    if open_invoices_cents < 0 or uninvoiced_orders_cents < 0:
        raise ValueError("open invoices and uninvoiced orders must not be negative")
    if credit_limit_cents is None:
        return None
    return credit_limit_cents - open_invoices_cents - uninvoiced_orders_cents


def credit_exceeded(
    credit_limit_cents: int | None, open_invoices_cents: int, uninvoiced_orders_cents: int
) -> bool:
    """True when a credit hold should be suggested: the exposure is above the limit.

    Using the whole limit exactly is still within it.
    """
    available = available_credit_cents(
        credit_limit_cents, open_invoices_cents, uninvoiced_orders_cents
    )
    return available is not None and available < 0

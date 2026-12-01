"""Constraints of carriers.agreement and carrier_rates (D98), against the migrated schema."""

import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from tests.test_registers_db import _carrier, _insert, _own_carrier

pytestmark = pytest.mark.usefixtures("clean_registers")


def _rate(engine: Engine, carrier: uuid.UUID, **kw: Any) -> uuid.UUID:
    values: dict[str, Any] = {
        "carrier_id": carrier,
        "valid_from": "2026-01-01",
        "km_price_e4": 12000,
        "minimum_charge_cents": 15000,
        **kw,
    }
    return _insert(engine, "carrier_rates", **values)


def test_agreement_by_carrier_type(test_engine: Engine) -> None:
    _carrier(test_engine, "Demo Contract Oy", agreement="contract")
    _carrier(test_engine, "Demo Spot Oy", agreement="spot")
    _own_carrier(test_engine)
    with pytest.raises(IntegrityError):
        _carrier(test_engine, "Demo None Oy", agreement=None)
    with pytest.raises(IntegrityError):
        _carrier(test_engine, "Demo Bad Oy", agreement="framework")
    with pytest.raises(IntegrityError):
        _own_carrier(test_engine, agreement="contract")


def test_rate_defaults_and_open_end(test_engine: Engine) -> None:
    rate = _rate(test_engine, _carrier(test_engine))
    with test_engine.connect() as conn:
        row = conn.execute(
            text("SELECT currency, valid_until FROM carrier_rates WHERE id = :i"), {"i": rate}
        ).one()
    assert tuple(row) == ("EUR", None)


@pytest.mark.parametrize(
    "values",
    [
        {"valid_until": "2025-12-31"},  # ends before it starts
        {"km_price_e4": -1},
        {"minimum_charge_cents": -1},
        {"currency": "eur"},
        {"currency": "SEK"},  # D98: always euros (revision 10744b89c6a5)
    ],
)
def test_rate_checks(test_engine: Engine, values: dict[str, Any]) -> None:
    carrier = _carrier(test_engine)
    with pytest.raises(IntegrityError):
        _rate(test_engine, carrier, **values)


def test_rate_periods_of_one_carrier_do_not_overlap(test_engine: Engine) -> None:
    carrier = _carrier(test_engine)
    _rate(test_engine, carrier, valid_until="2026-06-30")
    _rate(test_engine, carrier, valid_from="2026-07-01")  # renewal: a new row (D67)
    with pytest.raises(IntegrityError):
        _rate(test_engine, carrier, valid_from="2026-06-30", valid_until="2026-06-30")
    # Another carrier may have the same period.
    _rate(test_engine, _carrier(test_engine, "Demo Other Oy"), valid_until="2026-06-30")


def test_carrier_with_rates_cannot_be_deleted(test_engine: Engine) -> None:
    carrier = _carrier(test_engine)
    _rate(test_engine, carrier)
    with pytest.raises(IntegrityError), test_engine.begin() as conn:
        conn.execute(text("DELETE FROM carriers WHERE id = :i"), {"i": carrier})


def test_upgrade_gives_existing_subcontractors_a_contract(test_engine: Engine) -> None:
    from alembic import command

    from tests.test_registers_archiving_db import _config

    cfg = _config(test_engine)
    command.downgrade(cfg, "6b0acbaf3f8c")  # before D98
    try:
        with test_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO carriers (name, type, country) VALUES ('Demo Old Oy',"
                    " 'subcontractor', 'FI')"
                )
            )
        command.upgrade(cfg, "head")
        with test_engine.connect() as conn:
            agreement = conn.execute(
                text("SELECT agreement FROM carriers WHERE name = 'Demo Old Oy'")
            ).scalar()
        assert agreement == "contract"
    finally:
        command.upgrade(cfg, "head")

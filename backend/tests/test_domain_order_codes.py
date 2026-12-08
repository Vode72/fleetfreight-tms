import pytest

from domain.order_codes import (
    ORDER_CODE_PATTERN,
    format_order_code,
    is_valid_order_code,
    parse_order_code,
)


def test_format_pads_to_six_digits_and_grows() -> None:
    assert format_order_code(1) == "FF-000001"
    assert format_order_code(123) == "FF-000123"
    assert format_order_code(999_999) == "FF-999999"
    assert format_order_code(1_000_000) == "FF-1000000"


@pytest.mark.parametrize("number", [0, -1])
def test_number_starts_from_one(number: int) -> None:
    with pytest.raises(ValueError):
        format_order_code(number)


def test_number_must_be_an_int() -> None:
    with pytest.raises(TypeError):
        format_order_code(True)
    with pytest.raises(TypeError):
        format_order_code("1")  # type: ignore[arg-type]


@pytest.mark.parametrize("code", ["FF-000001", "FF-123456", "FF-1234567"])
def test_valid_codes(code: str) -> None:
    assert is_valid_order_code(code)
    assert format_order_code(parse_order_code(code)) == code


@pytest.mark.parametrize(
    "code",
    [
        "FF-00001",
        "ff-000001",
        "FF000001",
        "FF-00000a",
        "XX-000001",
        "FF-000001\n",
        " FF-000001",
        "",
    ],
)
def test_invalid_codes(code: str) -> None:
    assert not is_valid_order_code(code)
    with pytest.raises(ValueError):
        parse_order_code(code)


def test_pattern_is_the_documented_one() -> None:
    assert ORDER_CODE_PATTERN == r"^FF-[0-9]{6,}$"

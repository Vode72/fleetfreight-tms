import time

import pytest

from domain.free_text_hints import MAX_SCANNED_CHARS, Hint, HintKind, scan_free_text


def kinds(text: str | None) -> list[HintKind]:
    return [h.kind for h in scan_free_text(text)]


@pytest.mark.parametrize(
    "text",
    [
        "Keep at +2...+8 C",
        f"temperature -18 {chr(0xB0)}C",
        f"2-8{chr(0xB0)}C please",
        f"2{chr(0x2013)}8 {chr(0xBA)}C",
        "keep 4C",
        "chilled goods",
        "reefer trailer needed",
        "Pakaste, kylmäkuljetus",
        "Lämpötila max 8",
    ],
)
def test_temperature(text: str) -> None:
    assert HintKind.TEMPERATURE in kinds(text)


@pytest.mark.parametrize(
    "text", ["100 C", "10 cm wide", "item C5", "ABC 12C4", "pallet 120x80", "No hints here"]
)
def test_no_temperature(text: str) -> None:
    assert HintKind.TEMPERATURE not in kinds(text)


@pytest.mark.parametrize(
    "text",
    [
        "Call before arrival",
        "booking required",
        "book a time slot",
        "aikavaraus tarvitaan",
        "Soita ennen",
    ],
)
def test_appointment(text: str) -> None:
    assert HintKind.APPOINTMENT in kinds(text)


@pytest.mark.parametrize(
    "text",
    [
        "ref ABC12345",
        "Ref: 12345-6",
        "PO 998877",
        "viite ABC-1234",
        "order no 12345",
        "tilausnumero 4455",
    ],
)
def test_reference(text: str) -> None:
    assert HintKind.REFERENCE in kinds(text)


@pytest.mark.parametrize("text", ["po box", "reference only", "ref AB", "refer to the driver"])
def test_no_reference(text: str) -> None:
    assert HintKind.REFERENCE not in kinds(text)


def test_email() -> None:
    assert scan_free_text("write to dispatch@demo.example.com today") == [
        Hint(HintKind.EMAIL, "dispatch@demo.example.com")
    ]
    assert kinds("not an address: a@b") == []


def test_each_kind_once_in_a_fixed_order() -> None:
    text = "mail a@b.example.com, ref ABC1234, booking, 4C, 5C, c@d.example.com"
    assert kinds(text) == [
        HintKind.TEMPERATURE,
        HintKind.APPOINTMENT,
        HintKind.REFERENCE,
        HintKind.EMAIL,
    ]


def test_empty_and_none() -> None:
    assert scan_free_text(None) == []
    assert scan_free_text("") == []


def test_long_hostile_input_is_scanned_fast() -> None:
    texts = [
        "a" * 200_000,
        "1" * 200_000,
        "a." * 100_000,
        "a@" * 100_000,
        "ref " + "-" * 200_000,
        "1-" * 100_000,
        " " * 200_000,
    ]
    started = time.monotonic()
    for text in texts:
        scan_free_text(text)
    assert time.monotonic() - started < 2
    # the scan is cut: a hint after the limit is not found
    assert scan_free_text("x" * MAX_SCANNED_CHARS + " a@b.example.com") == []

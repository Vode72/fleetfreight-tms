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
        "slot 8-10",
        "slot at 08:30",
        "slot klo 14.00",
        "14:00 slot",
        "8-10 slot",
    ],
)
def test_appointment(text: str) -> None:
    assert HintKind.APPOINTMENT in kinds(text)


@pytest.mark.parametrize(
    "text",
    ["parking slot", "slot machine", "slot number five", "slot", "no slots left", "slot 1234567"],
)
def test_slot_alone_is_no_appointment(text: str) -> None:
    # "slot 1234567" is a number without a clock time shape (more than a time)
    assert HintKind.APPOINTMENT not in kinds(text)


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


@pytest.mark.parametrize(
    "text",
    [
        "po box",
        "PO box 12345",
        "po 998877",
        "Po 998877",
        "reference only",
        "ref AB",
        "refer to the driver",
        "PO",
        "POSTI 1234",
        "tapo 123456",
    ],
)
def test_no_reference(text: str) -> None:
    assert HintKind.REFERENCE not in kinds(text)


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("lastausviite 4455-A", HintKind.PICKUP_REFERENCE),
        ("Noutoviite: AB1234", HintKind.PICKUP_REFERENCE),
        ("loading ref 778899", HintKind.PICKUP_REFERENCE),
        ("Pickup reference #REL-2201", HintKind.PICKUP_REFERENCE),
        ("lastausviitteenä 4455-A", HintKind.PICKUP_REFERENCE),
        ("lastausviitenumero 4455", HintKind.PICKUP_REFERENCE),
        ("pick-up ref 778899", HintKind.PICKUP_REFERENCE),
        ("pick up reference 778899", HintKind.PICKUP_REFERENCE),
        ("purkuviite 99001", HintKind.DELIVERY_REFERENCE),
        ("purkuviitteeksi 99001", HintKind.DELIVERY_REFERENCE),
        ("unloading ref: 5566-B", HintKind.DELIVERY_REFERENCE),
    ],
)
def test_loading_and_unloading_references(text: str, kind: HintKind) -> None:
    # a generic label inside the loading or unloading label is no second hint
    assert kinds(text) == [kind]


@pytest.mark.parametrize(
    "text", ["lastausviite puuttuu", "loading ref AB", "delivery reference only", "purkuviite"]
)
def test_no_loading_or_unloading_reference(text: str) -> None:
    assert not {HintKind.PICKUP_REFERENCE, HintKind.DELIVERY_REFERENCE} & set(kinds(text))


@pytest.mark.parametrize("text", ["toimitusviite 12-3456", "Delivery reference 12-3456"])
def test_delivery_note_labels_stay_generic(text: str) -> None:
    # these also name the shipper's delivery note number: no unloading reference hint
    assert HintKind.DELIVERY_REFERENCE not in kinds(text)


def test_a_generic_reference_next_to_a_loading_reference() -> None:
    assert kinds("loading ref 778899, ref ABC1234") == [
        HintKind.REFERENCE,
        HintKind.PICKUP_REFERENCE,
    ]


def test_email() -> None:
    # the excerpt hides the name part (a person's data) but keeps the domain
    assert scan_free_text("write to dispatch@demo.example.com today") == [
        Hint(HintKind.EMAIL, "d***@demo.example.com")
    ]
    assert scan_free_text("x@demo.example.com") == [Hint(HintKind.EMAIL, "x***@demo.example.com")]
    assert "dispatch" not in scan_free_text("dispatch@demo.example.com")[0].excerpt
    assert kinds("not an address: a@b") == []


def test_each_kind_once_in_a_fixed_order() -> None:
    text = (
        "mail a@b.example.com, purkuviite 5566, ref ABC1234, lastausviite 4455, booking, 4C, 5C,"
        " c@d.example.com"
    )
    assert kinds(text) == [
        HintKind.TEMPERATURE,
        HintKind.APPOINTMENT,
        HintKind.REFERENCE,
        HintKind.PICKUP_REFERENCE,
        HintKind.DELIVERY_REFERENCE,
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
        "1 " * 100_000,
        "slot " * 40_000,
        "8-" * 100_000 + "slot",
        "PO " * 60_000,
    ]
    started = time.monotonic()
    for text in texts:
        scan_free_text(text)
    assert time.monotonic() - started < 2
    # the scan is cut: a hint after the limit is not found
    assert scan_free_text("x" * MAX_SCANNED_CHARS + " a@b.example.com") == []

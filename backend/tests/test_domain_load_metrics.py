from decimal import Decimal

import pytest

from domain.load_metrics import (
    LineLoad,
    LoadFactors,
    LoadTypeLimits,
    compute_metrics,
    ldm_deviation,
    line_ldm,
    line_pallet_places,
    line_volume_m3,
    non_positive_fields,
    suggest_load_type,
)
from domain.orders import LoadType, PalletType

D = Decimal


def eur(quantity: int, weight: str | None = None, **kw: object) -> LineLoad:
    return LineLoad(
        quantity=quantity,
        pallet_type=PalletType.EUR,
        weight_kg=D(weight) if weight else None,
        **kw,  # type: ignore[arg-type]
    )


def test_demo_example_20_eur_pallets_5000_kg_not_stackable() -> None:
    """D130: 8.0 LDM and chargeable weight max(5 000; 8.0 x 1 850) = 14 800 kg, suggestion PTL."""
    metrics = compute_metrics([eur(20, "5000")])
    assert metrics.ldm == D("8.00")
    assert metrics.actual_weight_kg == D("5000.00")
    assert metrics.pallet_places == 20
    assert metrics.chargeable_weight_kg == D("14800.00")
    assert suggest_load_type(metrics.ldm, metrics.actual_weight_kg) is LoadType.PTL


def test_stackable_line_halves_ldm_and_pallet_places() -> None:
    metrics = compute_metrics([eur(20, "5000", stackable=True)])
    assert metrics.ldm == D("4.00")
    assert metrics.pallet_places == 10
    # max(5 000; 4.0 x 1 850 = 7 400; 10 x 740 = 7 400)
    assert metrics.chargeable_weight_kg == D("7400.00")


def test_odd_stackable_quantity_rounds_places_up() -> None:
    assert line_pallet_places(eur(5, stackable=True)) == 3


def test_d133_three_stackable_eur_pallets_are_two_places_and_0_8_ldm() -> None:
    line = eur(3, stackable=True)
    assert line_pallet_places(line) == 2
    assert line_ldm(line) == D("0.8")  # not 3 x 0.4 / 2 = 0.6


def test_stackable_ldm_from_dimensions_uses_floor_places() -> None:
    # 1.2 x 1.2 m packages, 3 stackable: 2 floor places x 0.6 LDM
    line = LineLoad(quantity=3, length_cm=120, width_cm=120, stackable=True)
    assert line_ldm(line) == D("1.2")


def test_declared_ldm_is_not_halved_when_stackable() -> None:
    line = LineLoad(declared_ldm=D("3.5"), quantity=4, pallet_type=PalletType.EUR, stackable=True)
    assert line_ldm(line) == D("3.5")


def test_fin_pallet_is_half_a_loading_metre() -> None:
    line = LineLoad(quantity=4, pallet_type=PalletType.FIN)
    assert line_ldm(line) == D("2")  # 1.2 x 1.0 / 2.4 = 0.5 each


def test_dimensions_beat_the_pallet_type() -> None:
    # 1.2 x 1.2 m pallet marked EUR: the real footprint counts (0.6 LDM each).
    line = LineLoad(quantity=10, pallet_type=PalletType.EUR, length_cm=120, width_cm=120)
    assert line_ldm(line) == D("6")


def test_declared_ldm_overrides_and_is_not_halved() -> None:
    line = LineLoad(declared_ldm=D("13.6"), quantity=3, pallet_type=PalletType.EUR, stackable=True)
    assert line_ldm(line) == D("13.6")
    assert compute_metrics([line]).ldm == D("13.60")


def test_declared_pallet_places_override() -> None:
    line = eur(20, declared_pallet_places=33)
    assert line_pallet_places(line) == 33


def test_ftl_without_dimensions_via_declared_values() -> None:
    line = LineLoad(declared_ldm=D("13.6"), declared_pallet_places=33, weight_kg=D("12000"))
    metrics = compute_metrics([line])
    assert metrics.chargeable_weight_kg == D("25160.00")  # 13.6 x 1 850
    assert suggest_load_type(metrics.ldm, metrics.actual_weight_kg) is LoadType.FTL


def test_volume_from_dimensions_and_declared_volume() -> None:
    line = LineLoad(quantity=2, length_cm=120, width_cm=80, height_cm=100)
    assert line_volume_m3(line) == D("1.92")
    assert line_volume_m3(LineLoad(volume_m3=D("3.5"), quantity=2)) == D("3.5")
    assert line_volume_m3(LineLoad(quantity=2, length_cm=120, width_cm=80)) is None


def test_volume_factor_can_decide() -> None:
    # 30 m3 x 333 = 9 990 kg beats the 100 kg actual weight and 0.4 LDM x 1 850 = 740.
    line = eur(1, "100", volume_m3=D("30"))
    assert compute_metrics([line]).chargeable_weight_kg == D("9990.00")


def test_chargeable_weight_takes_the_actual_weight_when_it_is_the_greatest() -> None:
    metrics = compute_metrics([eur(2, "5000")])  # 0.8 LDM x 1 850 = 1 480
    assert metrics.chargeable_weight_kg == D("5000.00")


def test_factors_are_parameters() -> None:
    factors = LoadFactors(kg_per_ldm=D("1750"), kg_per_m3=D("300"), kg_per_pallet_place=D("700"))
    assert compute_metrics([eur(20, "5000")], factors).chargeable_weight_kg == D("14000.00")


def test_defaults_are_the_d40_factors() -> None:
    factors = LoadFactors()
    assert (factors.kg_per_ldm, factors.kg_per_m3, factors.kg_per_pallet_place) == (
        D(1850),
        D(333),
        D(740),
    )


def test_several_lines_add_up_and_missing_values_are_counted() -> None:
    metrics = compute_metrics([eur(10, "2000"), LineLoad(quantity=3), eur(5)])
    assert metrics.ldm == D("6.00")  # 10 x 0.4 + 5 x 0.4
    assert metrics.actual_weight_kg == D("2000.00")
    assert metrics.lines_without_weight == 2
    assert metrics.lines_without_ldm == 1


def test_no_lines_give_nothing() -> None:
    metrics = compute_metrics([])
    assert metrics.ldm is None and metrics.chargeable_weight_kg is None
    assert metrics.actual_weight_kg is None and metrics.pallet_places is None
    assert suggest_load_type(metrics.ldm, metrics.actual_weight_kg) is None


def test_rounding_is_half_up() -> None:
    # 3 x 0.4 / 2 = 0.6; a footprint of 1.0 x 0.3 m over 2.4 gives 0.125 per package.
    line = LineLoad(quantity=1, length_cm=100, width_cm=30)
    assert compute_metrics([line]).ldm == D("0.13")  # 0.125 -> 0.13, never banker's rounding


def test_non_positive_line_values_are_reported_not_raised() -> None:
    cases: tuple[dict[str, object], ...] = (
        {"quantity": 0},
        {"length_cm": 0},
        {"width_cm": -1},
        {"height_cm": 0},
        {"weight_kg": D("0")},
        {"volume_m3": D("-0.1")},
        {"declared_ldm": D("-1")},
        {"declared_pallet_places": 0},
    )
    for kw in cases:
        line = LineLoad(**kw)  # type: ignore[arg-type]
        assert non_positive_fields(line) == list(kw)
        compute_metrics([line])  # still computable
    assert non_positive_fields(eur(3, "100")) == []


def test_factors_and_limits_are_checked() -> None:
    with pytest.raises(ValueError):
        LoadFactors(kg_per_ldm=D("0"))
    with pytest.raises(ValueError):
        LoadTypeLimits(ltl_max_ldm=D("11"))


@pytest.mark.parametrize(
    ("ldm", "kg", "expected"),
    [
        ("2.4", "2500", LoadType.LTL),  # both limits are inclusive
        ("2.41", "100", LoadType.PTL),  # LDM over the LTL limit alone is enough
        ("1", "2501", LoadType.PTL),  # so is the weight alone
        ("10", "15000", LoadType.PTL),
        ("10.01", "100", LoadType.FTL),
        ("5", "15001", LoadType.FTL),
        ("13.6", "26000", LoadType.FTL),
        ("0.4", "100", LoadType.LTL),
    ],
)
def test_load_type_suggestion_rises_when_either_limit_is_exceeded(
    ldm: str, kg: str, expected: LoadType
) -> None:
    assert suggest_load_type(D(ldm), D(kg)) is expected


def test_suggestion_with_one_value_unknown() -> None:
    assert suggest_load_type(None, D("3000")) is LoadType.PTL
    assert suggest_load_type(D("12"), None) is LoadType.FTL


def test_suggestion_compares_the_actual_weight_not_the_chargeable_one() -> None:
    # 20 pallets, 1 000 kg: chargeable 14 800 kg, but the weight limit reads 1 000 kg; LDM 8 -> PTL.
    metrics = compute_metrics([eur(20, "1000")])
    assert suggest_load_type(metrics.ldm, metrics.actual_weight_kg) is LoadType.PTL
    # 5 pallets, 2 000 kg: chargeable 3 700 kg would be PTL by weight, the suggestion is LTL.
    small = compute_metrics([eur(5, "2000")])
    assert small.chargeable_weight_kg == D("3700.00")
    assert suggest_load_type(small.ldm, small.actual_weight_kg) is LoadType.LTL


def test_limits_are_parameters() -> None:
    limits = LoadTypeLimits(ltl_max_ldm=D("3"), ltl_max_kg=D("3000"))
    assert suggest_load_type(D("2.8"), D("2800"), limits) is LoadType.LTL


def test_total_quantity_counts_the_packages_of_the_lines() -> None:
    from domain.load_metrics import total_quantity

    assert total_quantity([]) is None
    assert total_quantity([LineLoad()]) is None
    assert total_quantity([LineLoad(quantity=20), LineLoad(), LineLoad(quantity=3)]) == 23


# --- D143: a declared LDM against the computed one


@pytest.mark.parametrize(
    ("quantity", "declared", "deviates"),
    [
        (20, "8.0", False),
        (20, "9.6", False),  # exactly 20 %
        (20, "9.7", True),
        (20, "6.4", False),
        (20, "6.3", True),
        (2, "1.3", False),  # 0.8 computed: over 20 %, but exactly 0.5 LDM
        (2, "1.4", True),
        (2, "0.4", False),  # half of it, but only 0.4 LDM
    ],
)
def test_a_deviation_needs_both_the_share_and_the_metres(
    quantity: int, declared: str, deviates: bool
) -> None:
    line = eur(quantity, declared_ldm=D(declared))
    assert (ldm_deviation(line, LoadType.PTL) is not None) is deviates


def test_an_ftl_deviates_only_when_too_little_is_declared() -> None:
    whole = eur(20, declared_ldm=D("13.6"))
    assert ldm_deviation(whole, LoadType.FTL) is None
    assert ldm_deviation(whole, LoadType.PTL) == (D("13.60"), D("8.00"))
    assert ldm_deviation(whole, None) is not None
    assert ldm_deviation(eur(20, declared_ldm=D(5)), LoadType.FTL) == (D("5.00"), D("8.00"))


def test_the_comparison_stacks_and_uses_the_dimensions_first() -> None:
    # stackable: 20 EUR pallets take 4.0 LDM, so 8.0 declared differs and 4.0 does not (D136)
    assert ldm_deviation(eur(20, stackable=True, declared_ldm=D(8)), LoadType.PTL) is not None
    assert ldm_deviation(eur(20, stackable=True, declared_ldm=D(4)), LoadType.PTL) is None
    # 120 x 120 cm: 0.6 LDM each, not the pallet type's 0.4
    wide = eur(10, length_cm=120, width_cm=120, declared_ldm=D(4))
    assert ldm_deviation(wide, LoadType.PTL) == (D("4.00"), D("6.00"))


def test_nothing_to_compare_is_no_deviation() -> None:
    assert ldm_deviation(eur(20), LoadType.PTL) is None
    assert ldm_deviation(LineLoad(quantity=3, declared_ldm=D(9)), LoadType.PTL) is None
    assert ldm_deviation(eur(20, declared_ldm=D(0)), LoadType.PTL) is None

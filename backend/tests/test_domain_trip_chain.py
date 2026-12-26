"""The Node-leg chain, the load on board, drive types and km (D13, D55, D133, D137, D151)."""

from collections.abc import Hashable
from decimal import Decimal

import pytest

from domain.equipment import LoadUnitType
from domain.km_types import (
    CarriedUnit,
    DriveType,
    KmGroup,
    LegKm,
    km_group,
    km_totals,
    unit_drive_types,
    validate_override,
)
from domain.trip_chain import (
    ChainLeg,
    ChainProblemCode,
    Handling,
    LoadProblemCode,
    is_tractor_transfer,
    job_chain_problems,
    orders_on_board,
    trip_chain_problems,
)
from domain.trip_vocabulary import OrderAction, TravelMode

ROAD, FERRY, RAIL = TravelMode.ROAD, TravelMode.FERRY, TravelMode.RAIL
LOAD, UNLOAD, REMAIN = OrderAction.LOAD, OrderAction.UNLOAD, OrderAction.REMAIN
C = ChainProblemCode


def _leg(
    ends: str, job: Hashable | None = "J1", mode: TravelMode = ROAD, attached: bool = True
) -> ChainLeg:
    start, end = ends.split(">")
    return ChainLeg(ends, start, end, mode, attached, job)


# The trailer goes to the port with tractor 1, alone on the ferry, and tractor 2 fetches it (D97).
EXPORT = [
    _leg("depot>yard", attached=False),
    _leg("yard>shipper"),
    _leg("shipper>port_a"),
    _leg("port_a>port_b", job=None, mode=FERRY),
    _leg("base>port_b", job="J2", attached=False),
    _leg("port_b>consignee", job="J2"),
    _leg("consignee>terminal", job="J2"),
]


def test_an_unaccompanied_ferry_trip_is_whole_although_tractor_2_starts_elsewhere() -> None:
    assert trip_chain_problems(EXPORT) == []
    assert job_chain_problems([x for x in EXPORT if x.job_id == "J1"]) == []
    assert job_chain_problems([x for x in EXPORT if x.job_id == "J2"]) == []


def test_an_accompanied_ferry_keeps_the_same_job() -> None:
    legs = [_leg("a>port_a"), _leg("port_a>port_b", mode=FERRY), _leg("port_b>c")]
    assert trip_chain_problems(legs) == [] and job_chain_problems(legs) == []


def test_the_drive_home_after_dropping_the_trailer_belongs_to_the_trip() -> None:
    assert trip_chain_problems([_leg("a>b"), _leg("b>home", attached=False)]) == []


def test_broken_chains_are_named_by_their_leg() -> None:
    def codes(legs: list[ChainLeg]) -> list[tuple[ChainProblemCode, Hashable]]:
        return [(p.code, p.leg_id) for p in trip_chain_problems(legs)]

    assert codes([_leg("a>b"), _leg("c>d")]) == [(C.LOAD_UNIT_GAP, "c>d")]
    assert codes([_leg("x>y", attached=False), _leg("a>b")]) == [(C.SOLO_NOT_CONNECTED, "x>y")]
    solo_gap = [_leg("x>y", attached=False), _leg("z>a", attached=False), _leg("a>b")]
    assert codes(solo_gap) == [(C.TRUCK_GAP, "z>a")]
    assert codes([_leg("a>b", mode=RAIL)]) == [(C.RAIL_WITH_JOB, "a>b")]
    assert (C.NOTHING_CARRIED, "a>b") in codes(
        [_leg("a>b", job=None, mode=FERRY, attached=False), _leg("b>c")]
    )
    assert [p.code for p in job_chain_problems([_leg("a>b"), _leg("c>d")])] == [C.TRUCK_GAP]


def test_solo_drives_of_two_jobs_join_and_must_lead_to_the_load_unit() -> None:
    def codes(*legs: ChainLeg) -> list[tuple[ChainProblemCode, Hashable]]:
        return [(p.code, p.leg_id) for p in trip_chain_problems(legs)]

    def solo(ends: str, job: str | None) -> ChainLeg:
        return _leg(ends, job=job, attached=False)

    # the tractor changes on the way to the load unit, or only one solo leg has its Job yet
    assert codes(solo("a>b", "J1"), solo("b>c", "J2"), _leg("c>d", job="J2")) == []
    assert codes(solo("a>b", None), solo("b>c", "J2"), _leg("c>d", job="J2")) == []
    # a driver swap: tractor 1 leaves home, tractor 2 comes from elsewhere
    swap = [_leg("a>b"), solo("b>home", "J1"), solo("base>b", "J2"), _leg("b>c", job="J2")]
    assert codes(*swap) == []
    # tractor 2 may already be on its way during the crossing
    crossing = [EXPORT[4], EXPORT[3]]
    assert codes(*EXPORT[:3], *crossing, *EXPORT[5:]) == []
    # no Job yet, or cancelled Jobs: still two tractors
    assert codes(_leg("a>b"), solo("b>home", None), solo("base>b", None), _leg("b>c")) == []
    # driving away from the load unit does not fetch it
    assert codes(solo("c>a", "J1"), _leg("c>d")) == [(C.SOLO_NOT_CONNECTED, "c>a")]
    assert codes(_leg("c>d"), solo("x>d", "J1")) == [(C.SOLO_NOT_CONNECTED, "x>d")]


def test_a_tractor_transfer_is_one_line_over_its_jobs() -> None:
    legs = [_leg("a>b", attached=False), _leg("x>y", job="J2", attached=False)]
    assert [(p.code, p.leg_id) for p in trip_chain_problems(legs)] == [(C.TRUCK_GAP, "x>y")]


def test_the_order_of_a_tractor_transfer_is_handled_along_the_tractors_line() -> None:
    legs = [_leg("a>b", attached=False), _leg("b>c", attached=False)]
    result = orders_on_board(legs, [Handling("O", "a", LOAD), Handling("O", "c", UNLOAD)])
    assert result.problems == ()


def test_an_order_for_a_wash_is_loaded_and_unloaded_at_the_wash() -> None:
    legs = [_leg("yard>wash"), _leg("wash>yard")]
    result = orders_on_board(legs, [Handling("O", "wash", LOAD), Handling("O", "wash", UNLOAD)])
    assert result.problems == () and not any(result.by_leg.values())


def test_a_tractor_transfer_has_no_load_unit_at_all() -> None:
    legs = [_leg("a>b", attached=False), _leg("b>c", attached=False)]
    assert is_tractor_transfer(legs) and trip_chain_problems(legs) == []
    assert not is_tractor_transfer(EXPORT) and not is_tractor_transfer([])


def test_an_order_is_on_board_from_its_loading_to_its_unloading() -> None:
    result = orders_on_board(
        EXPORT, [Handling("O1", "shipper", LOAD), Handling("O1", "consignee", UNLOAD)]
    )
    assert result.problems == ()
    assert {leg for leg, orders in result.by_leg.items() if orders} == {
        "shipper>port_a",
        "port_a>port_b",
        "port_b>consignee",
    }
    # the solo legs carry nothing and are not listed
    assert "base>port_b" not in result.by_leg


def test_unloading_and_loading_at_the_same_node_go_in_the_nodes_order() -> None:
    legs = [_leg("a>t"), _leg("t>b")]
    result = orders_on_board(
        legs,
        [
            Handling("O1", "a", LOAD),
            Handling("O2", "a", LOAD),
            Handling("O1", "t", UNLOAD),
            Handling("O2", "t", REMAIN),
            Handling("O3", "t", LOAD),
            Handling("O2", "b", UNLOAD),
            Handling("O3", "b", UNLOAD),
        ],
    )
    assert result.problems == ()
    assert result.by_leg == {"a>t": {"O1", "O2"}, "t>b": {"O2", "O3"}}


def test_wrong_handlings_are_reported() -> None:
    legs = [_leg("a>b"), _leg("b>c")]
    result = orders_on_board(
        legs,
        [
            Handling("O1", "a", UNLOAD),
            Handling("O2", "a", LOAD),
            Handling("O2", "b", LOAD),
            Handling("O3", "elsewhere", LOAD),
        ],
    )
    assert [(p.code, p.order_id) for p in result.problems] == [
        (LoadProblemCode.NOT_ON_BOARD, "O1"),
        (LoadProblemCode.ALREADY_ON_BOARD, "O2"),
        (LoadProblemCode.NODE_NOT_ON_TRIP, "O3"),
        (LoadProblemCode.NEVER_UNLOADED, "O2"),
    ]


# --- drive types and km


def _trailer(goods: bool, trip: str = "T") -> CarriedUnit:
    return CarriedUnit(trip, LoadUnitType.TRAILER, goods)


def _body(goods: bool, trip: str = "B") -> CarriedUnit:
    return CarriedUnit(trip, LoadUnitType.FIXED_BODY, goods)


def test_drive_types_are_derived_per_load_unit() -> None:
    assert unit_drive_types(ROAD, []) == {}
    assert unit_drive_types(ROAD, [_trailer(True)]) == {"T": DriveType.LOADED_TRAILER}
    assert unit_drive_types(ROAD, [_trailer(False)]) == {"T": DriveType.EMPTY_TRAILER}
    assert unit_drive_types(ROAD, [_body(True)]) == {"B": DriveType.LOADED_TRUCK}
    # an empty fixed body is an empty load unit, not solo (D133)
    assert unit_drive_types(ROAD, [_body(False)]) == {"B": DriveType.EMPTY_TRAILER}
    # a combination: two loaded trips, or one loaded and one empty (D137)
    assert unit_drive_types(ROAD, [_body(True), _trailer(True)]) == {
        "B": DriveType.LOADED_TRUCK,
        "T": DriveType.LOADED_TRAILER,
    }
    assert unit_drive_types(FERRY, [_trailer(True)]) == {}


def test_a_leg_counts_in_one_group() -> None:
    assert km_group(ROAD, []) is KmGroup.SOLO
    assert km_group(ROAD, [], truck_has_body=True) is KmGroup.EMPTY_TRAILER
    assert km_group(ROAD, [_trailer(False)]) is KmGroup.EMPTY_TRAILER
    assert km_group(ROAD, [_body(False), _trailer(True)]) is KmGroup.LOADED
    assert km_group(FERRY, [_trailer(True)]) is KmGroup.FERRY
    assert km_group(RAIL, [_trailer(True)]) is KmGroup.RAIL


def test_an_override_concerns_the_units_it_can_mean() -> None:
    units = [_body(False), _trailer(False)]
    assert unit_drive_types(ROAD, units, DriveType.LOADED_TRAILER) == {
        "B": DriveType.EMPTY_TRAILER,
        "T": DriveType.LOADED_TRAILER,
    }
    assert km_group(ROAD, [_trailer(True)], DriveType.EMPTY_TRAILER) is KmGroup.EMPTY_TRAILER
    # the trailer was taken off after the override: solo again
    assert km_group(ROAD, [], DriveType.LOADED_TRAILER) is KmGroup.SOLO


def test_an_override_needs_a_reason_and_a_fitting_road_leg() -> None:
    empty, loaded = [_trailer(False)], DriveType.LOADED_TRAILER
    validate_override(ROAD, empty, None, None)
    validate_override(ROAD, empty, loaded, "Demo: pallets returned without an order")
    for mode, units, override, reason in (
        (ROAD, empty, None, "Demo"),
        (ROAD, empty, loaded, " "),
        (FERRY, empty, loaded, "Demo"),
        (ROAD, empty, DriveType.SOLO, "Demo"),
        (ROAD, empty, DriveType.LOADED_TRUCK, "Demo"),
        (ROAD, [], DriveType.EMPTY_TRAILER, "Demo"),
        (ROAD, [], loaded, "Demo"),
    ):
        with pytest.raises(ValueError):
            validate_override(mode, units, override, reason)


def test_km_totals_count_a_shared_leg_once_and_leave_ferry_out_of_road_km() -> None:
    shared = LegKm("shared", KmGroup.LOADED, Decimal("120.5"))
    totals = km_totals(
        [
            shared,
            shared,
            LegKm("solo", KmGroup.SOLO, Decimal("30")),
            LegKm("empty", KmGroup.EMPTY_TRAILER, Decimal("20")),
            LegKm("sea", KmGroup.FERRY, Decimal("1100")),
            LegKm("unknown", KmGroup.LOADED, None),
        ]
    )
    assert totals.road == Decimal("170.5") and totals.empty == Decimal("50")
    assert totals.by_group[KmGroup.FERRY] == Decimal("1100")
    # unknown km are not zero km
    assert totals.missing == 1

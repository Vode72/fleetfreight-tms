"""The Node-leg chain of a trip and of a Job, and what is on board (D13, D55, D71). Pure module.

A trip follows its load unit (D14), but its legs are not always one line: when a trailer comes
off a ferry and tractor 2 drives to the port to fetch it, that solo leg belongs to the same trip
(D17). So continuity is checked twice: the legs with the load unit form one line, and each Job's
legs form their own (a Job may span several trips). Every solo stretch of a trip must touch the
load unit's line.
"""

from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from itertools import groupby, pairwise

from domain.trip_vocabulary import OrderAction, TravelMode


@dataclass(frozen=True)
class ChainLeg:
    """A leg as one trip sees it (`leg_trips`)."""

    leg_id: Hashable
    from_node: Hashable
    to_node: Hashable
    mode: TravelMode = TravelMode.ROAD
    # Whether this trip's load unit is on the leg.
    load_unit_attached: bool = True
    job_id: Hashable | None = None


class ChainProblemCode(StrEnum):
    # The load unit leaves from another Node than where it arrived.
    LOAD_UNIT_GAP = "load_unit_gap"
    # The Job's truck leaves from another Node than where it arrived.
    TRUCK_GAP = "truck_gap"
    # Driving without the load unit that neither reaches nor leaves it.
    SOLO_NOT_CONNECTED = "solo_not_connected"
    # A ferry or rail leg without the load unit and without a truck carries nothing.
    NOTHING_CARRIED = "nothing_carried"
    # Rail carries load units only (D63).
    RAIL_WITH_JOB = "rail_with_job"


@dataclass(frozen=True)
class ChainProblem:
    code: ChainProblemCode
    leg_id: Hashable


def _gaps(legs: Sequence[ChainLeg], code: ChainProblemCode) -> list[ChainProblem]:
    return [
        ChainProblem(code, second.leg_id)
        for first, second in pairwise(legs)
        if first.to_node != second.from_node
    ]


def job_chain_problems(legs: Sequence[ChainLeg]) -> list[ChainProblem]:
    """All legs of one Job in the truck's order, over every trip it serves."""
    return _gaps(legs, ChainProblemCode.TRUCK_GAP)


def trip_chain_problems(legs: Sequence[ChainLeg]) -> list[ChainProblem]:
    """The legs of one trip in the trip's order. An empty list means that the chain holds."""
    with_unit = [leg for leg in legs if leg.load_unit_attached]
    problems = _gaps(with_unit, ChainProblemCode.LOAD_UNIT_GAP)
    for leg in legs:
        if leg.mode is TravelMode.RAIL and leg.job_id is not None:
            problems.append(ChainProblem(ChainProblemCode.RAIL_WITH_JOB, leg.leg_id))
        if leg.mode is not TravelMode.ROAD and not leg.load_unit_attached and leg.job_id is None:
            problems.append(ChainProblem(ChainProblemCode.NOTHING_CARRIED, leg.leg_id))

    unit_nodes = {node for leg in with_unit for node in (leg.from_node, leg.to_node)}
    solo_runs = [
        list(run)
        for (attached, _job), run in groupby(legs, key=lambda x: (x.load_unit_attached, x.job_id))
        if not attached
    ]
    for run in solo_runs:
        problems.extend(_gaps(run, ChainProblemCode.TRUCK_GAP))
        # A tractor transfer (no load unit at all) has nothing to connect to.
        if unit_nodes and not {run[0].from_node, run[-1].to_node} & unit_nodes:
            problems.append(ChainProblem(ChainProblemCode.SOLO_NOT_CONNECTED, run[0].leg_id))
    return problems


def is_tractor_transfer(legs: Sequence[ChainLeg]) -> bool:
    return bool(legs) and not any(leg.load_unit_attached for leg in legs)


@dataclass(frozen=True)
class Handling:
    """One order handled at a Node for one trip (`order_nodes`), in the Node's own order."""

    order_id: Hashable
    node_id: Hashable
    action: OrderAction


class LoadProblemCode(StrEnum):
    NODE_NOT_ON_TRIP = "node_not_on_trip"
    # Loaded again while already on board.
    ALREADY_ON_BOARD = "already_on_board"
    # Unloaded or remaining without having been loaded before.
    NOT_ON_BOARD = "not_on_board"
    # Loaded but never unloaded on this trip.
    NEVER_UNLOADED = "never_unloaded"


@dataclass(frozen=True)
class LoadProblem:
    code: LoadProblemCode
    order_id: Hashable


@dataclass(frozen=True)
class OnBoard:
    """The orders on board on each leg that carries the load unit, by leg id."""

    by_leg: dict[Hashable, frozenset[Hashable]]
    problems: tuple[LoadProblem, ...]


def orders_on_board(legs: Sequence[ChainLeg], handlings: Iterable[Handling]) -> OnBoard:
    """Walk the load unit's line and apply every Node's handlings before leaving it."""
    line = [leg for leg in legs if leg.load_unit_attached]
    at_node: dict[Hashable, list[Handling]] = {}
    for handling in handlings:
        at_node.setdefault(handling.node_id, []).append(handling)

    on_board: set[Hashable] = set()
    problems: list[LoadProblem] = []

    def visit(node: Hashable) -> None:
        for h in at_node.pop(node, []):
            if h.action is OrderAction.LOAD:
                if h.order_id in on_board:
                    problems.append(LoadProblem(LoadProblemCode.ALREADY_ON_BOARD, h.order_id))
                on_board.add(h.order_id)
            elif h.order_id not in on_board:
                problems.append(LoadProblem(LoadProblemCode.NOT_ON_BOARD, h.order_id))
            elif h.action is OrderAction.UNLOAD:
                on_board.remove(h.order_id)

    by_leg: dict[Hashable, frozenset[Hashable]] = {}
    for leg in line:
        visit(leg.from_node)
        by_leg[leg.leg_id] = frozenset(on_board)
        visit(leg.to_node)
    problems += [
        LoadProblem(LoadProblemCode.NODE_NOT_ON_TRIP, h.order_id)
        for rest in at_node.values()
        for h in rest
    ]
    problems += [
        LoadProblem(LoadProblemCode.NEVER_UNLOADED, order) for order in sorted(on_board, key=str)
    ]
    return OnBoard(by_leg, tuple(problems))

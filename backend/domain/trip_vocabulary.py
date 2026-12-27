"""Shared vocabulary of trips, Nodes and legs (2C-2a-1). Pure domain module.

A Node is one physical stop and does not belong to a trip (D71); a leg joins two consecutive
Nodes (D13), and a trip gets its Nodes through its legs. The values are stored; the database
CHECKs follow these enums.
"""

from enum import StrEnum

from domain.locations import LocationType


class TravelMode(StrEnum):
    ROAD = "road"
    FERRY = "ferry"
    # Like an unaccompanied ferry leg: never a Job (D63).
    RAIL = "rail"


class NodeType(StrEnum):
    TRACTOR_START = "tractor_start"
    LOAD_UNIT_PICKUP = "load_unit_pickup"
    LOAD_UNIT_DROPOFF = "load_unit_dropoff"
    LOADING = "loading"
    UNLOADING = "unloading"
    TERMINAL = "terminal"
    PORT_DEPARTURE = "port_departure"
    PORT_ARRIVAL = "port_arrival"
    RAIL_DEPARTURE = "rail_departure"
    RAIL_ARRIVAL = "rail_arrival"
    WORKSHOP = "workshop"
    INSPECTION = "inspection"
    WASH = "wash"
    PARKING = "parking"
    CUSTOMS = "customs"
    BORDER_CROSSING = "border_crossing"


class NodeActivity(StrEnum):
    """What is done with the equipment at a Node (chapter 3, `nodes`)."""

    COUPLE = "couple"
    DECOUPLE = "decouple"
    # Tractor 1's Job ends and tractor 2's begins; the trip goes on (D18, D78).
    TRACTOR_CHANGE = "tractor_change"
    PLUG_IN = "plug_in"
    SEAL = "seal"


class HandlingMode(StrEnum):
    # The driver waits while the load unit is handled.
    LIVE = "live"
    # The load unit is left behind.
    DROP = "drop"


class OrderAction(StrEnum):
    LOAD = "load"
    UNLOAD = "unload"
    # Stays on board at a terminal that needs an instruction for it (D33).
    REMAIN = "remain"


class LegPurpose(StrEnum):
    RETURN_TO_BASE = "return_to_base"


class KmSource(StrEnum):
    """Where a leg's planned km come from: by hand until there is a routing service."""

    MANUAL = "manual"
    ROUTING = "routing"


class RoundTripRole(StrEnum):
    """A trip's role in its round trip (D134); no value = no role."""

    OUTBOUND = "outbound"
    RETURN = "return"
    POSITIONING = "positioning"


class NoticeChannel(StrEnum):
    """How the driver announces the arrival to the place (D99)."""

    WHATSAPP = "whatsapp"
    CALL = "call"
    SMS = "sms"


class RoundTripStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


# Node types that only make sense at one kind of place. The others may be anywhere: a trailer is
# picked up or left at a terminal, a depot, a port or a customer.
_LOCATION_TYPE: dict[NodeType, LocationType] = {
    NodeType.TERMINAL: LocationType.TERMINAL,
    NodeType.PORT_DEPARTURE: LocationType.PORT,
    NodeType.PORT_ARRIVAL: LocationType.PORT,
    NodeType.RAIL_DEPARTURE: LocationType.RAIL_TERMINAL,
    NodeType.RAIL_ARRIVAL: LocationType.RAIL_TERMINAL,
    NodeType.BORDER_CROSSING: LocationType.BORDER_CROSSING,
}


def location_fits(node_type: NodeType, location_type: LocationType) -> bool:
    required = _LOCATION_TYPE.get(node_type)
    return required is None or required is location_type

"""Read-only register lists (rekisterinäkymät): trucks, load units and terminals.

Every signed-in role may read these lists. There are no write endpoints here; editing comes in
its own PR. Archived rows (D72) are hidden unless `include_archived=true`.

Dimensions and temperatures are Decimal in the database and are returned as decimal strings
(Pydantic's JSON form for Decimal), so no precision is lost on the way to the UI.
"""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AfterValidator, BaseModel
from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.auth.deps import AuthContext, current_context
from db.models import Carrier, Customer, LoadUnit, Location, Truck
from db.session import get_session
from domain.equipment import BodyType, LoadUnitType, Ownership, TruckType
from domain.listing import (
    DEFAULT_LIMIT,
    LIKE_ESCAPE,
    MAX_LIMIT,
    MAX_OFFSET,
    MAX_SEARCH_LENGTH,
    like_pattern,
    validate_search,
)
from domain.locations import LocationType

router = APIRouter(tags=["registers"])

SessionDep = Annotated[Session, Depends(get_session)]
# Any signed-in role (admin, planner, viewer) may read the registers.
ReaderDep = Annotated[AuthContext, Depends(current_context)]
SearchQuery = Annotated[
    Annotated[str, AfterValidator(validate_search)] | None, Query(max_length=MAX_SEARCH_LENGTH)
]
IncludeArchivedQuery = Annotated[bool, Query()]
LimitQuery = Annotated[int, Query(ge=1, le=MAX_LIMIT)]
OffsetQuery = Annotated[int, Query(ge=0, le=MAX_OFFSET)]


class Page(BaseModel):
    total: int
    limit: int
    offset: int


class TruckItem(BaseModel):
    id: UUID
    registration: str
    type: TruckType
    carrier_id: UUID
    carrier_name: str
    length_m: Decimal
    max_gross_weight_kg: int
    max_combination_weight_kg: int | None
    axles: int
    low_fifth_wheel: bool
    drawbar_hitch: bool
    home_location_name: str | None
    archived_at: datetime | None


class TruckPage(Page):
    items: list[TruckItem]


class LoadUnitItem(BaseModel):
    id: UUID
    registration: str
    type: LoadUnitType
    body_type: BodyType
    carrier_id: UUID
    carrier_name: str
    # Fixed bodies only: the truck the body belongs to (D39).
    truck_registration: str | None
    internal_length_m: Decimal
    ldm: Decimal | None
    pallet_places: int | None
    max_gross_weight_kg: int | None
    tail_lift: bool
    side_doors: bool
    ownership: Ownership
    archived_at: datetime | None


class LoadUnitPage(Page):
    items: list[LoadUnitItem]


class TerminalItem(BaseModel):
    id: UUID
    name: str
    postal_code: str | None
    city: str | None
    country: str
    loading_docks: int
    cold_storage: bool
    temperature_min: Decimal | None
    temperature_max: Decimal | None
    reefer_plug_count: int | None
    # D101: a place without coordinates is shown as "location missing", never guessed.
    has_coordinates: bool
    archived_at: datetime | None


class TerminalPage(Page):
    items: list[TerminalItem]


def _carrier_name() -> tuple[Any, Any]:
    """Carrier display name: its own name, or for the own carrier the own company's name (D73)."""
    owner = aliased(Customer)
    return owner, func.coalesce(Carrier.name, owner.name)


def _count(session: Session, query: Select[Any]) -> int:
    total = session.execute(select(func.count()).select_from(query.order_by(None).subquery()))
    return int(total.scalar_one())


@router.get("/trucks", response_model=TruckPage)
def list_trucks(
    _: ReaderDep,
    session: SessionDep,
    search: SearchQuery = None,
    type: Annotated[TruckType | None, Query()] = None,
    carrier_id: Annotated[UUID | None, Query()] = None,
    include_archived: IncludeArchivedQuery = False,
    limit: LimitQuery = DEFAULT_LIMIT,
    offset: OffsetQuery = 0,
) -> TruckPage:
    owner, carrier_name = _carrier_name()
    home = aliased(Location)
    query = (
        select(Truck, carrier_name.label("carrier_name"), home.name.label("home_location_name"))
        .join(Carrier, Carrier.id == Truck.carrier_id)
        .outerjoin(owner, owner.id == Carrier.customer_id)
        .outerjoin(home, home.id == Truck.home_location_id)
    )
    if not include_archived:
        query = query.where(Truck.archived_at.is_(None))
    if type is not None:
        query = query.where(Truck.type == type.value)
    if carrier_id is not None:
        query = query.where(Truck.carrier_id == carrier_id)
    pattern = like_pattern(search)
    if pattern is not None:
        query = query.where(Truck.registration.ilike(pattern, escape=LIKE_ESCAPE))

    total = _count(session, query)
    rows = session.execute(
        query.order_by(Truck.registration, Truck.id).limit(limit).offset(offset)
    ).all()
    items = [
        TruckItem(
            id=truck.id,
            registration=truck.registration,
            type=TruckType(truck.type),
            carrier_id=truck.carrier_id,
            carrier_name=name,
            length_m=truck.length_m,
            max_gross_weight_kg=truck.max_gross_weight_kg,
            max_combination_weight_kg=truck.max_combination_weight_kg,
            axles=truck.axles,
            low_fifth_wheel=truck.low_fifth_wheel,
            drawbar_hitch=truck.drawbar_hitch,
            home_location_name=home_name,
            archived_at=truck.archived_at,
        )
        for truck, name, home_name in rows
    ]
    return TruckPage(items=items, total=total, limit=limit, offset=offset)


@router.get("/load-units", response_model=LoadUnitPage)
def list_load_units(
    _: ReaderDep,
    session: SessionDep,
    search: SearchQuery = None,
    type: Annotated[LoadUnitType | None, Query()] = None,
    body_type: Annotated[BodyType | None, Query()] = None,
    carrier_id: Annotated[UUID | None, Query()] = None,
    include_archived: IncludeArchivedQuery = False,
    limit: LimitQuery = DEFAULT_LIMIT,
    offset: OffsetQuery = 0,
) -> LoadUnitPage:
    owner, carrier_name = _carrier_name()
    query = (
        select(
            LoadUnit,
            carrier_name.label("carrier_name"),
            Truck.registration.label("truck_registration"),
        )
        .join(Carrier, Carrier.id == LoadUnit.carrier_id)
        .outerjoin(owner, owner.id == Carrier.customer_id)
        .outerjoin(Truck, Truck.id == LoadUnit.truck_id)
    )
    if not include_archived:
        query = query.where(LoadUnit.archived_at.is_(None))
    if type is not None:
        query = query.where(LoadUnit.type == type.value)
    if body_type is not None:
        query = query.where(LoadUnit.body_type == body_type.value)
    if carrier_id is not None:
        query = query.where(LoadUnit.carrier_id == carrier_id)
    pattern = like_pattern(search)
    if pattern is not None:
        # A fixed body is also found by its truck's registration.
        query = query.where(
            or_(
                LoadUnit.registration.ilike(pattern, escape=LIKE_ESCAPE),
                Truck.registration.ilike(pattern, escape=LIKE_ESCAPE),
            )
        )

    total = _count(session, query)
    rows = session.execute(
        query.order_by(LoadUnit.registration, LoadUnit.id).limit(limit).offset(offset)
    ).all()
    items = [
        LoadUnitItem(
            id=unit.id,
            registration=unit.registration,
            type=LoadUnitType(unit.type),
            body_type=BodyType(unit.body_type),
            carrier_id=unit.carrier_id,
            carrier_name=name,
            truck_registration=truck_registration,
            internal_length_m=unit.internal_length_m,
            ldm=unit.ldm,
            pallet_places=unit.pallet_places,
            max_gross_weight_kg=unit.max_gross_weight_kg,
            tail_lift=unit.tail_lift,
            side_doors=unit.side_doors,
            ownership=Ownership(unit.ownership),
            archived_at=unit.archived_at,
        )
        for unit, name, truck_registration in rows
    ]
    return LoadUnitPage(items=items, total=total, limit=limit, offset=offset)


@router.get("/terminals", response_model=TerminalPage)
def list_terminals(
    _: ReaderDep,
    session: SessionDep,
    search: SearchQuery = None,
    country: Annotated[str | None, Query(pattern="^[A-Z]{2}$")] = None,
    include_archived: IncludeArchivedQuery = False,
    limit: LimitQuery = DEFAULT_LIMIT,
    offset: OffsetQuery = 0,
) -> TerminalPage:
    query = select(Location).where(Location.type == LocationType.TERMINAL.value)
    if not include_archived:
        query = query.where(Location.archived_at.is_(None))
    if country is not None:
        query = query.where(Location.country == country)
    pattern = like_pattern(search)
    if pattern is not None:
        query = query.where(
            or_(
                Location.name.ilike(pattern, escape=LIKE_ESCAPE),
                Location.city.ilike(pattern, escape=LIKE_ESCAPE),
            )
        )

    total = _count(session, query)
    rows = session.scalars(query.order_by(Location.name, Location.id).limit(limit).offset(offset))
    items = []
    for place in rows:
        # The terminal CHECK (D33, D103) guarantees these two for type = 'terminal'.
        # Explicit check instead of assert, which `python -O` would remove.
        if place.loading_docks is None or place.cold_storage is None:
            raise RuntimeError(f"terminal {place.id} violates the terminal CHECK")
        items.append(
            TerminalItem(
                id=place.id,
                name=place.name,
                postal_code=place.postal_code,
                city=place.city,
                country=place.country,
                loading_docks=place.loading_docks,
                cold_storage=place.cold_storage,
                temperature_min=place.temperature_min,
                temperature_max=place.temperature_max,
                reefer_plug_count=place.reefer_plug_count,
                has_coordinates=place.latitude is not None,
                archived_at=place.archived_at,
            )
        )
    return TerminalPage(items=items, total=total, limit=limit, offset=offset)

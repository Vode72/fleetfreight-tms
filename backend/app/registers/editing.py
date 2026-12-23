"""Register editing: add and edit trucks and terminals, archive and restore all three registers.

Admins and planners may write; viewers only read (lists in `router.py`). Rows are archived, not
deleted (D72): physical deletion is not offered here. The single-row rules live in the pure
domain modules (`domain.equipment`, `domain.locations`); the database repeats them as CHECKs.

PATCH takes any subset of the fields: the stored row and the change are merged and the whole
result is validated, so a partial update can never leave a combination the rules refuse.
"""

import logging
import unicodedata
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Self
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)
from sqlalchemy import or_, select
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session, aliased

from app.auth.deps import AuthContext, current_context, require_role
from db.models import Carrier, Customer, LoadUnit, Location, LtlLinehaul, Truck
from db.session import get_session
from domain.equipment import (
    LoadUnitType,
    TruckType,
    validate_fixed_body_host,
    validate_truck,
    validate_vehicle,
)
from domain.locations import (
    LocationType,
    validate_postal_code,
    validate_site_features,
    validate_terminal_fields,
    validate_timezone,
)
from domain.parties import validate_name
from domain.registers import archive, normalize_registration
from domain.roles import Role

router = APIRouter(tags=["registers"])
# Who changed what and when (no personal data: user and row ids only).
audit = logging.getLogger("fleetfreight.registers")

SessionDep = Annotated[Session, Depends(get_session)]
ReaderDep = Annotated[AuthContext, Depends(current_context)]
# Planners archive equipment too: taking a vehicle out of use is everyday traffic planning work.
EditorDep = Annotated[AuthContext, Depends(require_role(Role.ADMIN, Role.PLANNER))]
# Closing a terminal changes the network: only admins archive and restore terminals
# (Toni 3.12.2026).
AdminDep = Annotated[AuthContext, Depends(require_role(Role.ADMIN))]

# A truck's home base is one of our terminals (Toni 3.12.2026).
HOME_LOCATION_TYPES = (LocationType.TERMINAL,)

# Unique constraints that mean "already exists" (409), with a stable code for the UI.
_DUPLICATES = {
    "uq_trucks_registration": "registration_taken",
    "uq_load_units_registration": "registration_taken",
    "uq_load_units_truck_id": "truck_has_body",
    "uq_locations_name": "name_taken",
    "uq_departments_name": "name_taken",
    "uq_customers_name": "name_taken",
}
# Other 409 codes: fixed_body_active, truck_archived, carrier_archived, row_archived,
# linehaul_active, thermo_linehaul_active. Rule refusals that span tables are 422 with a code:
# carrier_inactive, home_invalid, fixed_body_host.


def _no_control_chars(value: str) -> str:
    """Control and format characters never reach the database: NUL (which PostgreSQL refuses),
    line and paragraph separators, and invisible or bidirectional marks that could make a
    registration or name look like another one."""
    if any(unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp") for char in value):
        raise ValueError("control characters are not allowed")
    return value


_Clean = AfterValidator(_no_control_chars)
Text20 = Annotated[str, Field(max_length=20), _Clean]
Text30 = Annotated[str, Field(max_length=30), _Clean]
Text64 = Annotated[str, Field(max_length=64), _Clean]
Text100 = Annotated[str, Field(max_length=100), _Clean]
Text200 = Annotated[str, Field(max_length=200), _Clean]
Text500 = Annotated[str, Field(max_length=500), _Clean]


Length = Annotated[Decimal, Field(gt=0, max_digits=5, decimal_places=2)]
Temperature = Annotated[Decimal, Field(ge=-99, le=99, max_digits=4, decimal_places=1)]
Coordinate = Annotated[Decimal, Field(max_digits=9, decimal_places=6)]
Weight = Annotated[int, Field(gt=0, le=200_000)]


# --- schemas


class TruckFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    registration: Text30
    type: TruckType
    carrier_id: UUID
    length_m: Length
    kerb_weight_kg: Weight
    max_gross_weight_kg: Weight
    axles: Annotated[int, Field(ge=1, le=10)]
    fifth_wheel_from_front_m: Length | None = None
    low_fifth_wheel: bool = False
    drawbar_hitch: bool = False
    max_combination_weight_kg: Weight | None = None
    home_location_id: UUID | None = None

    @field_validator("registration")
    @classmethod
    def _registration(cls, value: str) -> str:
        return normalize_registration(value)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        validate_vehicle(
            length_m=self.length_m,
            kerb_weight_kg=self.kerb_weight_kg,
            max_gross_weight_kg=self.max_gross_weight_kg,
            axles=self.axles,
        )
        validate_truck(
            length_m=self.length_m,
            fifth_wheel_from_front_m=self.fifth_wheel_from_front_m,
            max_gross_weight_kg=self.max_gross_weight_kg,
            max_combination_weight_kg=self.max_combination_weight_kg,
        )
        return self


class TruckPatch(BaseModel):
    """Any subset of TruckFields; the merged row is validated as a whole."""

    model_config = ConfigDict(extra="forbid")

    registration: Text30 | None = None
    type: TruckType | None = None
    carrier_id: UUID | None = None
    length_m: Length | None = None
    kerb_weight_kg: Weight | None = None
    max_gross_weight_kg: Weight | None = None
    axles: Annotated[int, Field(ge=1, le=10)] | None = None
    fifth_wheel_from_front_m: Length | None = None
    low_fifth_wheel: bool | None = None
    drawbar_hitch: bool | None = None
    max_combination_weight_kg: Weight | None = None
    home_location_id: UUID | None = None


class TruckDetail(TruckFields):
    model_config = ConfigDict(extra="ignore")

    id: UUID
    carrier_name: str
    home_location_name: str | None
    # The fixed body on this truck (D39), if any: type and carrier changes must keep it valid.
    fixed_body_registration: str | None
    archived_at: datetime | None


class TerminalFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Text200
    address: Text500 | None = None
    postal_code: Text20 | None = None
    city: Text100 | None = None
    country: Annotated[str, Field(pattern="^[A-Z]{2}$")]
    timezone: Text64
    latitude: Annotated[Coordinate, Field(ge=-90, le=90)] | None = None
    longitude: Annotated[Coordinate, Field(ge=-180, le=180)] | None = None
    loading_docks: Annotated[int, Field(ge=0, le=1000)]
    cold_storage: bool
    temperature_min: Temperature | None = None
    temperature_max: Temperature | None = None
    reefer_plug_count: Annotated[int, Field(ge=0, le=1000)] | None = None
    booking_required: bool = False
    max_vehicle_length_m: Length | None = None
    side_loading_possible: bool = False
    # D106: None = not known (Plan Check: OPEN).
    forklift_available: bool | None = None
    mobile_ramp_available: bool | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return validate_name(value)

    @field_validator("address", "city")
    @classmethod
    def _blank_is_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, value: str) -> str:
        return validate_timezone(value)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.postal_code is not None:
            self.postal_code = (
                validate_postal_code(self.country, self.postal_code)
                if self.postal_code.strip()
                else None
            )
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude are given together or not at all")
        validate_site_features(
            LocationType.TERMINAL,
            forklift_available=self.forklift_available,
            tail_lift_required=None,
            mobile_ramp_available=self.mobile_ramp_available,
        )
        validate_terminal_fields(
            LocationType.TERMINAL,
            loading_docks=self.loading_docks,
            cold_storage=self.cold_storage,
            temperature_min=self.temperature_min,
            temperature_max=self.temperature_max,
            reefer_plug_count=self.reefer_plug_count,
        )
        return self


class TerminalPatch(BaseModel):
    """Any subset of TerminalFields; send null to clear an optional field."""

    model_config = ConfigDict(extra="forbid")

    name: Text200 | None = None
    address: Text500 | None = None
    postal_code: Text20 | None = None
    city: Text100 | None = None
    country: Annotated[str, Field(pattern="^[A-Z]{2}$")] | None = None
    timezone: Text64 | None = None
    latitude: Annotated[Coordinate, Field(ge=-90, le=90)] | None = None
    longitude: Annotated[Coordinate, Field(ge=-180, le=180)] | None = None
    loading_docks: Annotated[int, Field(ge=0, le=1000)] | None = None
    cold_storage: bool | None = None
    temperature_min: Temperature | None = None
    temperature_max: Temperature | None = None
    reefer_plug_count: Annotated[int, Field(ge=0, le=1000)] | None = None
    booking_required: bool | None = None
    max_vehicle_length_m: Length | None = None
    side_loading_possible: bool | None = None
    forklift_available: bool | None = None
    mobile_ramp_available: bool | None = None


class TerminalDetail(TerminalFields):
    model_config = ConfigDict(extra="ignore")

    id: UUID
    archived_at: datetime | None


class ArchiveState(BaseModel):
    id: UUID
    archived_at: datetime | None


class Option(BaseModel):
    id: UUID
    name: str


class BodyHostOption(BaseModel):
    """An active rigid truck a fixed body can sit on (D39): same carrier, one body per truck."""

    id: UUID
    name: str
    carrier_id: UUID
    has_body: bool


class RegisterOptions(BaseModel):
    """Choices for the forms: active rows only (D72, archived rows are not offered)."""

    carriers: list[Option]
    home_locations: list[Option]
    body_hosts: list[BodyHostOption]


# --- helpers

# Fields a PATCH may not clear with null (required in the full row).
_TRUCK_REQUIRED = {
    "registration",
    "type",
    "carrier_id",
    "length_m",
    "kerb_weight_kg",
    "max_gross_weight_kg",
    "axles",
    "low_fifth_wheel",
    "drawbar_hitch",
}
_TERMINAL_REQUIRED = {
    "name",
    "country",
    "timezone",
    "loading_docks",
    "cold_storage",
    "booking_required",
    "side_loading_possible",
}


def _merge(current: dict[str, Any], patch: BaseModel, required: set[str]) -> dict[str, Any]:
    changes = patch.model_dump(exclude_unset=True)
    cleared = sorted(k for k, v in changes.items() if v is None and k in required)
    if cleared:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"required fields cannot be cleared: {cleared}"
        )
    return {**current, **changes}


def _validated[M: BaseModel](model: type[M], data: dict[str, Any]) -> M:
    try:
        return model.model_validate(data)
    except ValidationError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            error.errors(include_url=False, include_context=False, include_input=False),
        ) from error


def _utc(value: datetime | None) -> datetime | None:
    """Timestamps leave the API in UTC, whatever time zone the database session uses."""
    return value.astimezone(UTC) if value is not None else None


def _commit(session: Session, *, flush_only: bool = False) -> None:
    """Commit (or only flush, to get ids for child rows); a duplicate registration or name
    becomes 409 with a stable code."""
    try:
        if flush_only:
            session.flush()
        else:
            session.commit()
    except DataError as error:
        session.rollback()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "a value does not fit the database"
        ) from error
    except IntegrityError as error:
        session.rollback()
        constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        if constraint in _DUPLICATES:
            raise HTTPException(status.HTTP_409_CONFLICT, _DUPLICATES[constraint]) from error
        # Any other database rule mirrors a domain rule that should have caught it first.
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "the row breaks a database rule"
        ) from error


def _audit(ctx: AuthContext, action: str, kind: str, row_id: UUID) -> None:
    audit.info("register %s: %s %s by user %s", action, kind, row_id, ctx.user.id)


def _not_archived(archived_at: datetime | None) -> None:
    """An archived row is restored before it is edited (the UI offers only Restore)."""
    if archived_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "row_archived")


def _carrier_archived(session: Session, carrier_id: UUID) -> None:
    """Equipment of a carrier that has been archived stays archived (restore the carrier first)."""
    carrier = session.get(Carrier, carrier_id)
    if carrier is not None and carrier.archived_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "carrier_archived")


def _current_linehauls(
    session: Session, terminal_id: UUID, *, thermo_only: bool = False
) -> list[LtlLinehaul]:
    """LTL linehauls from or to the terminal that are valid today or later (D96)."""
    query = select(LtlLinehaul).where(
        or_(
            LtlLinehaul.origin_terminal_id == terminal_id,
            LtlLinehaul.destination_terminal_id == terminal_id,
        ),
        or_(LtlLinehaul.valid_until.is_(None), LtlLinehaul.valid_until >= datetime.now(UTC).date()),
    )
    if thermo_only:
        query = query.where(LtlLinehaul.temperature_controlled.is_(True))
    return list(session.scalars(query))


def _active_carrier(session: Session, carrier_id: UUID) -> Carrier:
    carrier = session.get(Carrier, carrier_id)
    if carrier is None or carrier.archived_at is not None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "carrier_inactive")
    return carrier


def _active_home(session: Session, location_id: UUID) -> Location:
    place = session.get(Location, location_id)
    if (
        place is None
        or place.archived_at is not None
        or LocationType(place.type) not in HOME_LOCATION_TYPES
    ):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "home_invalid")
    return place


def _truck_or_404(session: Session, truck_id: UUID) -> Truck:
    truck = session.get(Truck, truck_id)
    if truck is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "truck not found")
    return truck


def _terminal_or_404(session: Session, terminal_id: UUID) -> Location:
    place = session.get(Location, terminal_id)
    if place is None or place.type != LocationType.TERMINAL.value:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "terminal not found")
    return place


def _load_unit_or_404(session: Session, unit_id: UUID) -> LoadUnit:
    unit = session.get(LoadUnit, unit_id)
    if unit is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "load unit not found")
    return unit


def _fixed_body(session: Session, truck_id: UUID) -> LoadUnit | None:
    return session.scalars(select(LoadUnit).where(LoadUnit.truck_id == truck_id)).first()


def _carrier_display(session: Session, carrier: Carrier) -> str:
    """Own carrier is named after the own company (D73)."""
    if carrier.name is not None:
        return carrier.name
    owner = session.get(Customer, carrier.customer_id) if carrier.customer_id else None
    return owner.name if owner is not None else ""


_TRUCK_COLUMNS = tuple(TruckFields.model_fields)
_TERMINAL_COLUMNS = tuple(TerminalFields.model_fields)


def _truck_detail(session: Session, truck: Truck) -> TruckDetail:
    carrier = session.get(Carrier, truck.carrier_id)
    home = session.get(Location, truck.home_location_id) if truck.home_location_id else None
    body = _fixed_body(session, truck.id)
    values = {c: getattr(truck, c) for c in _TRUCK_COLUMNS}
    values["type"] = TruckType(truck.type)
    return TruckDetail.model_construct(
        **values,
        id=truck.id,
        carrier_name=_carrier_display(session, carrier) if carrier is not None else "",
        home_location_name=home.name if home is not None else None,
        fixed_body_registration=body.registration if body is not None else None,
        archived_at=_utc(truck.archived_at),
    )


def _terminal_detail(place: Location) -> TerminalDetail:
    return TerminalDetail.model_construct(
        **{c: getattr(place, c) for c in _TERMINAL_COLUMNS},
        id=place.id,
        archived_at=_utc(place.archived_at),
    )


def _check_truck_links(session: Session, truck: Truck | None, row: TruckFields) -> None:
    """Carrier and home must be active when they are set or changed; a fixed body stays valid."""
    if truck is None or row.carrier_id != truck.carrier_id:
        _active_carrier(session, row.carrier_id)
    if row.home_location_id is not None and (
        truck is None or row.home_location_id != truck.home_location_id
    ):
        _active_home(session, row.home_location_id)
    if truck is not None:
        body = _fixed_body(session, truck.id)
        if body is not None:
            try:
                validate_fixed_body_host(
                    truck_type=row.type,
                    truck_carrier_id=row.carrier_id,
                    load_unit_carrier_id=body.carrier_id,
                )
            except ValueError as error:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT, "fixed_body_host"
                ) from error


# --- form choices


@router.get("/register-options", response_model=RegisterOptions)
def register_options(_: ReaderDep, session: SessionDep) -> RegisterOptions:
    owner = aliased(Customer)
    carriers = session.execute(
        select(Carrier.id, Carrier.name, owner.name)
        .outerjoin(owner, owner.id == Carrier.customer_id)
        .where(Carrier.archived_at.is_(None))
    ).all()
    homes = session.execute(
        select(Location.id, Location.name)
        .where(
            Location.archived_at.is_(None),
            Location.type.in_([t.value for t in HOME_LOCATION_TYPES]),
        )
        .order_by(Location.name)
    ).all()
    carrier_options = sorted(
        (Option(id=cid, name=name or owner_name or "") for cid, name, owner_name in carriers),
        key=lambda o: o.name,
    )
    hosts = session.execute(
        select(Truck.id, Truck.registration, Truck.carrier_id, LoadUnit.id)
        .outerjoin(LoadUnit, LoadUnit.truck_id == Truck.id)
        .where(Truck.archived_at.is_(None), Truck.type == TruckType.RIGID_TRUCK.value)
        .order_by(Truck.registration)
    ).all()
    return RegisterOptions(
        carriers=carrier_options,
        home_locations=[Option(id=lid, name=name) for lid, name in homes],
        body_hosts=[
            BodyHostOption(id=tid, name=reg, carrier_id=cid, has_body=body is not None)
            for tid, reg, cid, body in hosts
        ],
    )


# --- trucks


@router.get("/trucks/{truck_id}", response_model=TruckDetail)
def get_truck(truck_id: UUID, _: ReaderDep, session: SessionDep) -> TruckDetail:
    return _truck_detail(session, _truck_or_404(session, truck_id))


@router.post("/trucks", response_model=TruckDetail, status_code=status.HTTP_201_CREATED)
def create_truck(body: TruckFields, ctx: EditorDep, session: SessionDep) -> TruckDetail:
    _check_truck_links(session, None, body)
    truck = Truck(**_truck_values(body))
    session.add(truck)
    _commit(session)
    _audit(ctx, "create", "truck", truck.id)
    return _truck_detail(session, truck)


def _truck_values(row: TruckFields) -> dict[str, Any]:
    values = row.model_dump()
    values["type"] = row.type.value
    return values


@router.patch("/trucks/{truck_id}", response_model=TruckDetail)
def update_truck(
    truck_id: UUID, body: TruckPatch, ctx: EditorDep, session: SessionDep
) -> TruckDetail:
    truck = _truck_or_404(session, truck_id)
    _not_archived(truck.archived_at)
    current = {c: getattr(truck, c) for c in _TRUCK_COLUMNS}
    row = _validated(TruckFields, _merge(current, body, _TRUCK_REQUIRED))
    _check_truck_links(session, truck, row)
    for column, value in _truck_values(row).items():
        setattr(truck, column, value)
    _commit(session)
    _audit(ctx, "update", "truck", truck.id)
    return _truck_detail(session, truck)


@router.post("/trucks/{truck_id}/archive", response_model=ArchiveState)
def archive_truck(truck_id: UUID, ctx: EditorDep, session: SessionDep) -> ArchiveState:
    truck = _truck_or_404(session, truck_id)
    body = _fixed_body(session, truck.id)
    if body is not None and body.archived_at is None:
        # The body cannot be planned without its truck: archive the body first (rule 8, the
        # planner decides; nothing is archived behind their back).
        raise HTTPException(status.HTTP_409_CONFLICT, "fixed_body_active")
    truck.archived_at = archive(truck.archived_at, datetime.now(UTC))
    _commit(session)
    _audit(ctx, "archive", "truck", truck.id)
    return ArchiveState(id=truck.id, archived_at=_utc(truck.archived_at))


@router.post("/trucks/{truck_id}/unarchive", response_model=ArchiveState)
def unarchive_truck(truck_id: UUID, ctx: EditorDep, session: SessionDep) -> ArchiveState:
    truck = _truck_or_404(session, truck_id)
    _carrier_archived(session, truck.carrier_id)
    truck.archived_at = None
    _commit(session)
    _audit(ctx, "unarchive", "truck", truck.id)
    return ArchiveState(id=truck.id, archived_at=None)


# --- load units (archive only here; the form comes in its own PR)


@router.post("/load-units/{unit_id}/archive", response_model=ArchiveState)
def archive_load_unit(unit_id: UUID, ctx: EditorDep, session: SessionDep) -> ArchiveState:
    unit = _load_unit_or_404(session, unit_id)
    unit.archived_at = archive(unit.archived_at, datetime.now(UTC))
    _commit(session)
    _audit(ctx, "archive", "load_unit", unit.id)
    return ArchiveState(id=unit.id, archived_at=_utc(unit.archived_at))


@router.post("/load-units/{unit_id}/unarchive", response_model=ArchiveState)
def unarchive_load_unit(unit_id: UUID, ctx: EditorDep, session: SessionDep) -> ArchiveState:
    unit = _load_unit_or_404(session, unit_id)
    if unit.type == LoadUnitType.FIXED_BODY.value and unit.truck_id is not None:
        truck = session.get(Truck, unit.truck_id)
        if truck is not None and truck.archived_at is not None:
            # A body cannot be in use while its truck is archived: restore the truck first.
            raise HTTPException(status.HTTP_409_CONFLICT, "truck_archived")
    _carrier_archived(session, unit.carrier_id)
    unit.archived_at = None
    _commit(session)
    _audit(ctx, "unarchive", "load_unit", unit.id)
    return ArchiveState(id=unit.id, archived_at=None)


# --- terminals


@router.get("/terminals/{terminal_id}", response_model=TerminalDetail)
def get_terminal(terminal_id: UUID, _: ReaderDep, session: SessionDep) -> TerminalDetail:
    return _terminal_detail(_terminal_or_404(session, terminal_id))


@router.post("/terminals", response_model=TerminalDetail, status_code=status.HTTP_201_CREATED)
def create_terminal(body: TerminalFields, ctx: EditorDep, session: SessionDep) -> TerminalDetail:
    place = Location(type=LocationType.TERMINAL.value, **body.model_dump())
    session.add(place)
    _commit(session)
    _audit(ctx, "create", "terminal", place.id)
    return _terminal_detail(place)


@router.patch("/terminals/{terminal_id}", response_model=TerminalDetail)
def update_terminal(
    terminal_id: UUID, body: TerminalPatch, ctx: EditorDep, session: SessionDep
) -> TerminalDetail:
    place = _terminal_or_404(session, terminal_id)
    _not_archived(place.archived_at)
    current = {c: getattr(place, c) for c in _TERMINAL_COLUMNS}
    row = _validated(TerminalFields, _merge(current, body, _TERMINAL_REQUIRED))
    # Linehauls rest on the terminal: a thermo line needs its cold storage (D33), and the
    # timetable is local time in the terminal's country and time zone (D96). The planner ends
    # or moves the lines first (rule 8); a place that really moves is a new row.
    if (
        place.cold_storage
        and not row.cold_storage
        and _current_linehauls(session, place.id, thermo_only=True)
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "thermo_linehaul_active")
    if (row.country, row.timezone) != (place.country, place.timezone) and _current_linehauls(
        session, place.id
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "linehaul_active")
    for column, value in row.model_dump().items():
        setattr(place, column, value)
    _commit(session)
    _audit(ctx, "update", "terminal", place.id)
    return _terminal_detail(place)


@router.post("/terminals/{terminal_id}/archive", response_model=ArchiveState)
def archive_terminal(terminal_id: UUID, ctx: AdminDep, session: SessionDep) -> ArchiveState:
    place = _terminal_or_404(session, terminal_id)
    if _current_linehauls(session, place.id):
        raise HTTPException(status.HTTP_409_CONFLICT, "linehaul_active")
    place.archived_at = archive(place.archived_at, datetime.now(UTC))
    _commit(session)
    _audit(ctx, "archive", "terminal", place.id)
    return ArchiveState(id=place.id, archived_at=_utc(place.archived_at))


@router.post("/terminals/{terminal_id}/unarchive", response_model=ArchiveState)
def unarchive_terminal(terminal_id: UUID, ctx: AdminDep, session: SessionDep) -> ArchiveState:
    place = _terminal_or_404(session, terminal_id)
    place.archived_at = None
    _commit(session)
    _audit(ctx, "unarchive", "terminal", place.id)
    return ArchiveState(id=place.id, archived_at=None)

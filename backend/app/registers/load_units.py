"""Load unit editing (register part 2a): add and edit trailers and fixed bodies.

Admins and planners write, everyone signed in reads (archiving lives in `editing.py`). The single
row rules come from `domain.equipment` and are repeated by the database CHECKs; the rules that
span tables (the truck of a fixed body, the reefer structure) are checked here.

Thermo models (FB, FD, FS) carry a reefer structure (D76): one machine at the front, one
evaporator unit per compartment (FB, FS: front; FD: front and rear) and one compartment per
evaporator unit. A new thermo load unit is created with it, and an edit may change the machine's
name and power source and the compartments' temperature ranges, but not the structure itself
(`validate_thermo_structure_kept`). Every reefer body has its machine (D76, 3.12.2026), so
`reefer: null` is refused for a reefer body; the two FD zones are always controlled separately.
The service periods of the machine (ATP, reefer service) are edited later (part 2b).
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Self
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.registers.editing import (
    EditorDep,
    Length,
    ReaderDep,
    SessionDep,
    Temperature,
    Text30,
    Text100,
    Weight,
    _active_carrier,
    _audit,
    _carrier_display,
    _commit,
    _load_unit_or_404,
    _merge,
    _not_archived,
    _utc,
    _validated,
)
from db.models import Carrier, Compartment, LoadUnit, ReeferEvaporator, ReeferUnit, Truck
from domain.equipment import (
    THERMO_ZONES,
    BodyType,
    CouplingType,
    EvaporatorPosition,
    LoadUnitType,
    ModelCode,
    Ownership,
    PartitionSpec,
    PowerSource,
    TruckType,
    is_thermo,
    validate_cargo_space,
    validate_compartment,
    validate_fixed_body_host,
    validate_load_unit,
    validate_model_code,
    validate_partition,
    validate_partition_usable,
    validate_securing,
    validate_tail_lift_capacity,
    validate_thermo_structure_kept,
    validate_zones,
)
from domain.registers import normalize_registration

router = APIRouter(tags=["registers"])

Inner = Annotated[Decimal, Field(gt=0, max_digits=4, decimal_places=2)]
Count = Annotated[int, Field(ge=0, le=1000)]


# --- schemas


class CompartmentFields(BaseModel):
    """One temperature zone: what it can hold (the load's set point lives on the order)."""

    model_config = ConfigDict(extra="forbid")

    temperature_min: Temperature
    temperature_max: Temperature
    independently_controlled: bool = False

    @model_validator(mode="after")
    def _range(self) -> Self:
        if self.temperature_min > self.temperature_max:
            raise ValueError("temperature_min must not be above temperature_max")
        return self


class ReeferFields(BaseModel):
    """The machine and its compartments, in order from the front (D76)."""

    model_config = ConfigDict(extra="forbid")

    unit_name: Text100
    power_source: PowerSource
    # D27, D76: can be plugged in at the quay, on the vessel and at terminals; None = not known.
    plug_in_capable: bool | None = None
    compartments: Annotated[list[CompartmentFields], Field(min_length=1, max_length=2)]

    @field_validator("unit_name")
    @classmethod
    def _name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("unit_name must not be empty")
        return stripped

    @model_validator(mode="after")
    def _electric_plugs_in(self) -> Self:
        if self.power_source is PowerSource.ELECTRIC and self.plug_in_capable is False:
            raise ValueError("an electric reefer unit is plugged in to run")
        return self


class LoadUnitData(BaseModel):
    """The stored fields of a load unit (shared by the request and the response)."""

    model_config = ConfigDict(extra="forbid")

    type: LoadUnitType
    # Fixed bodies only: the rigid truck the body sits on (D39).
    truck_id: UUID | None = None
    carrier_id: UUID
    registration: Text30
    body_type: BodyType
    coupling_type: CouplingType | None = None
    model_code: ModelCode | None = None
    internal_length_m: Length
    internal_width_m: Inner
    internal_height_m: Inner
    door_height_m: Inner | None = None
    external_length_m: Length | None = None
    kingpin_from_front_m: Length | None = None
    external_height_m: Inner | None = None
    external_width_m: Inner | None = None
    ldm: Length | None = None
    pallet_places: Count | None = None
    kerb_weight_kg: Weight | None = None
    max_gross_weight_kg: Weight | None = None
    axles: Annotated[int, Field(ge=1, le=10)] | None = None
    xl_certified: bool = False
    coil_well: bool = False
    tir_cable: bool = False
    top_loading: bool = False
    tail_lift: bool = False
    side_doors: bool = False
    rail_craneable: bool = False
    # Partition (D76): FD only; the flag itself follows the model code.
    partition_thickness_mm: Annotated[int, Field(gt=0, le=500)] = 50
    partition_step_pallet_rows: Annotated[int, Field(ge=1, le=10)] = 1
    min_pallets_front: Annotated[int, Field(ge=0, le=66)] = 4
    min_pallets_rear: Annotated[int, Field(ge=0, le=66)] = 4
    partition_max_rear_share: Annotated[Decimal, Field(gt=0, le=1, decimal_places=3)] | None = None
    # Securing equipment (D108); None = not known.
    lashing_point_count: Count | None = None
    lashing_point_capacity_dan: Annotated[int, Field(gt=0, le=100_000)] | None = None
    load_lock_bars: Count | None = None
    anti_slip_mats: bool | None = None
    lashing_strap_count: Count | None = None
    lashing_strap_capacity_dan: Annotated[int, Field(gt=0, le=100_000)] | None = None
    lashing_strap_stf_dan: Annotated[int, Field(gt=0, le=10_000)] | None = None
    # D111: tail lift lifting capacity (with a tail lift only) and a pallet jack carried.
    tail_lift_capacity_kg: Annotated[int, Field(gt=0, le=10_000)] | None = None
    pallet_jack: bool | None = None
    ownership: Ownership = Ownership.OWN
    lease_valid_from: date | None = None
    lease_valid_until: date | None = None
    # The machine and compartments: required for FB, FD, FS; reefer bodies only.
    reefer: ReeferFields | None = None


class LoadUnitFields(LoadUnitData):
    """A load unit as sent by the form: the rules of one row are checked here."""

    @field_validator("registration")
    @classmethod
    def _registration(cls, value: str) -> str:
        return normalize_registration(value)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        validate_load_unit(
            unit_type=self.type,
            truck_id=self.truck_id,
            external_length_m=self.external_length_m,
            kerb_weight_kg=self.kerb_weight_kg,
            max_gross_weight_kg=self.max_gross_weight_kg,
            axles=self.axles,
            ownership=self.ownership,
            lease_valid_from=self.lease_valid_from,
            lease_valid_until=self.lease_valid_until,
            coupling_type=self.coupling_type,
            kingpin_from_front_m=self.kingpin_from_front_m,
            tail_lift=self.tail_lift,
            rail_craneable=self.rail_craneable,
        )
        validate_model_code(self.model_code, self.body_type, self.side_doors)
        validate_cargo_space(
            internal_height_m=self.internal_height_m,
            internal_width_m=self.internal_width_m,
            door_height_m=self.door_height_m,
            external_height_m=self.external_height_m,
            external_width_m=self.external_width_m,
        )
        validate_partition(self.partition_spec())
        validate_partition_usable(self.partition_spec(), self.pallet_places)
        if self.partition_max_rear_share is not None and self.model_code is not ModelCode.FD:
            raise ValueError("partition_max_rear_share applies to FD (with a partition) only")
        validate_securing(
            self.lashing_point_count,
            self.lashing_point_capacity_dan,
            self.load_lock_bars,
            self.lashing_strap_count,
            self.lashing_strap_capacity_dan,
            self.lashing_strap_stf_dan,
        )
        validate_tail_lift_capacity(self.tail_lift, self.tail_lift_capacity_kg)
        # D76 (3.12.2026): every reefer body has its reefer unit; insulated bodies without one
        # are not used.
        if is_thermo(self.body_type) and self.reefer is None:
            raise ValueError("a reefer body needs its reefer unit and compartments")
        if self.reefer is not None:
            if not is_thermo(self.body_type):
                raise ValueError("only a reefer body has a reefer unit")
            flags = [c.independently_controlled for c in self.reefer.compartments]
            validate_zones(len(flags), flags, self.model_code)
            if self.model_code in THERMO_ZONES and len(flags) != len(zones_of(self.model_code)):
                raise ValueError("the compartments must match the model's evaporator units")
        return self

    def partition_spec(self) -> PartitionSpec:
        return PartitionSpec(
            internal_length_m=self.internal_length_m,
            partition=self.model_code is ModelCode.FD,
            thickness_mm=self.partition_thickness_mm,
            step_pallet_rows=self.partition_step_pallet_rows,
            min_pallets_front=self.min_pallets_front,
            min_pallets_rear=self.min_pallets_rear,
            max_rear_share=self.partition_max_rear_share,
        )


class LoadUnitPatch(BaseModel):
    """Any subset of LoadUnitFields except the type; the merged row is validated as a whole."""

    model_config = ConfigDict(extra="forbid")

    truck_id: UUID | None = None
    carrier_id: UUID | None = None
    registration: Text30 | None = None
    body_type: BodyType | None = None
    coupling_type: CouplingType | None = None
    model_code: ModelCode | None = None
    internal_length_m: Length | None = None
    internal_width_m: Inner | None = None
    internal_height_m: Inner | None = None
    door_height_m: Inner | None = None
    external_length_m: Length | None = None
    kingpin_from_front_m: Length | None = None
    external_height_m: Inner | None = None
    external_width_m: Inner | None = None
    ldm: Length | None = None
    pallet_places: Count | None = None
    kerb_weight_kg: Weight | None = None
    max_gross_weight_kg: Weight | None = None
    axles: Annotated[int, Field(ge=1, le=10)] | None = None
    xl_certified: bool | None = None
    coil_well: bool | None = None
    tir_cable: bool | None = None
    top_loading: bool | None = None
    tail_lift: bool | None = None
    side_doors: bool | None = None
    rail_craneable: bool | None = None
    partition_thickness_mm: Annotated[int, Field(gt=0, le=500)] | None = None
    partition_step_pallet_rows: Annotated[int, Field(ge=1, le=10)] | None = None
    min_pallets_front: Annotated[int, Field(ge=0, le=66)] | None = None
    min_pallets_rear: Annotated[int, Field(ge=0, le=66)] | None = None
    partition_max_rear_share: Annotated[Decimal, Field(gt=0, le=1, decimal_places=3)] | None = None
    lashing_point_count: Count | None = None
    lashing_point_capacity_dan: Annotated[int, Field(gt=0, le=100_000)] | None = None
    load_lock_bars: Count | None = None
    anti_slip_mats: bool | None = None
    lashing_strap_count: Count | None = None
    lashing_strap_capacity_dan: Annotated[int, Field(gt=0, le=100_000)] | None = None
    lashing_strap_stf_dan: Annotated[int, Field(gt=0, le=10_000)] | None = None
    tail_lift_capacity_kg: Annotated[int, Field(gt=0, le=10_000)] | None = None
    pallet_jack: bool | None = None
    ownership: Ownership | None = None
    lease_valid_from: date | None = None
    lease_valid_until: date | None = None
    reefer: ReeferFields | None = None


class LoadUnitDetail(LoadUnitData):
    model_config = ConfigDict(extra="ignore")

    id: UUID
    carrier_name: str
    truck_registration: str | None
    archived_at: datetime | None


# Fields a PATCH may not clear with null.
_REQUIRED = {
    "carrier_id",
    "registration",
    "body_type",
    "internal_length_m",
    "internal_width_m",
    "internal_height_m",
    "xl_certified",
    "coil_well",
    "tir_cable",
    "top_loading",
    "tail_lift",
    "side_doors",
    "rail_craneable",
    "partition_thickness_mm",
    "partition_step_pallet_rows",
    "min_pallets_front",
    "min_pallets_rear",
    "ownership",
}
# Columns stored as they are (enums are stored as their values).
_COLUMNS = tuple(name for name in LoadUnitFields.model_fields if name != "reefer")


# --- helpers


def zones_of(model_code: ModelCode | None) -> tuple[EvaporatorPosition, ...]:
    """Evaporator units of a new reefer structure: by the thermo code (D76); a reefer body
    without a code gets one unit at the front and one compartment."""
    if model_code is not None and model_code in THERMO_ZONES:
        return THERMO_ZONES[model_code]
    return (EvaporatorPosition.FRONT,)


def _reefer_of(session: Session, unit: LoadUnit) -> ReeferFields | None:
    machine = session.scalar(select(ReeferUnit).where(ReeferUnit.load_unit_id == unit.id))
    if machine is None:
        return None
    rows = session.scalars(
        select(Compartment).where(Compartment.load_unit_id == unit.id).order_by(Compartment.number)
    )
    return ReeferFields.model_construct(
        unit_name=machine.unit_name,
        power_source=PowerSource(machine.power_source),
        plug_in_capable=machine.plug_in_capable,
        compartments=[
            CompartmentFields.model_construct(
                temperature_min=row.temperature_min,
                temperature_max=row.temperature_max,
                independently_controlled=row.independently_controlled,
            )
            for row in rows
        ],
    )


def _current(session: Session, unit: LoadUnit) -> dict[str, Any]:
    values: dict[str, Any] = {name: getattr(unit, name) for name in _COLUMNS}
    reefer = _reefer_of(session, unit)
    # A machine without compartments (not created by this API) is left out of the merge, so an
    # unrelated edit is not refused for it.
    values["reefer"] = reefer.model_dump() if reefer is not None and reefer.compartments else None
    return values


def _detail(session: Session, unit: LoadUnit) -> LoadUnitDetail:
    carrier = session.get(Carrier, unit.carrier_id)
    truck = session.get(Truck, unit.truck_id) if unit.truck_id else None
    # Validated (not constructed), so the stored text becomes the enums of the schema.
    return LoadUnitDetail.model_validate(
        {
            **_current(session, unit),
            "id": unit.id,
            "carrier_name": _carrier_display(session, carrier) if carrier is not None else "",
            "truck_registration": truck.registration if truck is not None else None,
            "archived_at": _utc(unit.archived_at),
        }
    )


def _row_values(row: LoadUnitFields) -> dict[str, Any]:
    values = row.model_dump(exclude={"reefer"})
    for name, value in values.items():
        if hasattr(value, "value"):  # StrEnum -> stored text
            values[name] = value.value
    values["partition"] = row.model_code is ModelCode.FD
    return values


def _check_links(session: Session, unit: LoadUnit | None, row: LoadUnitFields) -> None:
    """Carrier active when set or changed; a fixed body sits on an active rigid truck of the
    same carrier (D39)."""
    if unit is None or row.carrier_id != unit.carrier_id:
        _active_carrier(session, row.carrier_id)
    if row.truck_id is None:
        return
    truck = session.get(Truck, row.truck_id)
    if truck is None or (
        truck.archived_at is not None and (unit is None or unit.truck_id != row.truck_id)
    ):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "truck_inactive")
    try:
        validate_fixed_body_host(
            truck_type=TruckType(truck.type),
            truck_carrier_id=truck.carrier_id,
            load_unit_carrier_id=row.carrier_id,
        )
    except ValueError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "fixed_body_host") from error


def _write_reefer(session: Session, unit: LoadUnit, reefer: ReeferFields, *, new: bool) -> None:
    """Create the structure for a new thermo unit, or update names and ranges in place."""
    code = ModelCode(unit.model_code) if unit.model_code else None
    # D76 (3.12.2026): the two FD zones, front and rear of the partition, are always controlled
    # separately (e.g. front -20 °C, rear +5 °C); the set points belong to the load.
    separate = code is ModelCode.FD
    try:
        for number, compartment in enumerate(reefer.compartments, start=1):
            validate_compartment(number, compartment.temperature_min, compartment.temperature_max)
    except ValueError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    if new:
        machine = ReeferUnit(
            load_unit_id=unit.id,
            unit_name=reefer.unit_name,
            power_source=reefer.power_source.value,
            plug_in_capable=reefer.plug_in_capable,
        )
        session.add(machine)
        _commit(session, flush_only=True)
        for number, (position, compartment) in enumerate(
            zip(zones_of(code), reefer.compartments, strict=True), start=1
        ):
            evaporator = ReeferEvaporator(
                reefer_unit_id=machine.id, load_unit_id=unit.id, position=position.value
            )
            session.add(evaporator)
            _commit(session, flush_only=True)
            session.add(
                Compartment(
                    load_unit_id=unit.id,
                    evaporator_id=evaporator.id,
                    number=number,
                    temperature_min=compartment.temperature_min,
                    temperature_max=compartment.temperature_max,
                    independently_controlled=separate or compartment.independently_controlled,
                )
            )
        return
    machine_row = session.scalar(select(ReeferUnit).where(ReeferUnit.load_unit_id == unit.id))
    rows = list(
        session.scalars(
            select(Compartment)
            .where(Compartment.load_unit_id == unit.id)
            .order_by(Compartment.number)
        )
    )
    if machine_row is None or len(rows) != len(reefer.compartments):
        # The structure is fixed by the model code; it is never rebuilt by an edit.
        raise HTTPException(status.HTTP_409_CONFLICT, "thermo_structure")
    machine_row.unit_name = reefer.unit_name
    machine_row.power_source = reefer.power_source.value
    machine_row.plug_in_capable = reefer.plug_in_capable
    for row, compartment in zip(rows, reefer.compartments, strict=True):
        row.temperature_min = compartment.temperature_min
        row.temperature_max = compartment.temperature_max
        row.independently_controlled = separate or compartment.independently_controlled


# --- endpoints


@router.get("/load-units/{unit_id}", response_model=LoadUnitDetail)
def get_load_unit(unit_id: UUID, _: ReaderDep, session: SessionDep) -> LoadUnitDetail:
    return _detail(session, _load_unit_or_404(session, unit_id))


@router.post("/load-units", response_model=LoadUnitDetail, status_code=status.HTTP_201_CREATED)
def create_load_unit(body: LoadUnitFields, ctx: EditorDep, session: SessionDep) -> LoadUnitDetail:
    _check_links(session, None, body)
    if body.reefer is not None and len(body.reefer.compartments) != len(zones_of(body.model_code)):
        # A new structure follows the model (D76): FD two zones, others one.
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "compartments must match the model"
        )
    unit = LoadUnit(**_row_values(body))
    session.add(unit)
    _commit(session, flush_only=True)
    if body.reefer is not None:
        _write_reefer(session, unit, body.reefer, new=True)
    _commit(session)
    _audit(ctx, "create", "load_unit", unit.id)
    return _detail(session, unit)


@router.patch("/load-units/{unit_id}", response_model=LoadUnitDetail)
def update_load_unit(
    unit_id: UUID, body: LoadUnitPatch, ctx: EditorDep, session: SessionDep
) -> LoadUnitDetail:
    unit = _load_unit_or_404(session, unit_id)
    _not_archived(unit.archived_at)
    current = _current(session, unit)
    merged = _merge(current, body, _REQUIRED)
    merged["type"] = unit.type
    # Removing the tail lift removes its capacity too, unless the request sets one (D111).
    changes = body.model_dump(exclude_unset=True)
    if changes.get("tail_lift") is False and "tail_lift_capacity_kg" not in changes:
        merged["tail_lift_capacity_kg"] = None
    row = _validated(LoadUnitFields, merged)
    try:
        validate_thermo_structure_kept(
            ModelCode(unit.model_code) if unit.model_code else None,
            row.model_code,
            BodyType(unit.body_type),
            row.body_type,
        )
    except ValueError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, "thermo_structure") from error
    _check_links(session, unit, row)
    for column, value in _row_values(row).items():
        setattr(unit, column, value)
    # Flush now, so a duplicate registration or truck is answered 409 before the reefer queries
    # would autoflush it outside the error handling.
    _commit(session, flush_only=True)
    if row.reefer is not None:
        has_machine = session.scalar(
            select(ReeferUnit.id).where(ReeferUnit.load_unit_id == unit.id)
        )
        # A reefer body recorded without its machine gets one now (D76: always a machine).
        _write_reefer(session, unit, row.reefer, new=has_machine is None)
    _commit(session)
    _audit(ctx, "update", "load_unit", unit.id)
    return _detail(session, unit)

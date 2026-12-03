import { useEffect, useState, type ReactNode, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import {
  decimalText,
  integerText,
  isDecimal,
  normalizeDecimal,
  parseInteger,
  saveFailure,
  type ErrorKey,
  type FieldErrors,
} from "./editing";
import { CheckField, EditPanel, FormFooter, SelectField, TextField } from "./EditPanel";

type LoadUnitDetail = components["schemas"]["LoadUnitDetail"];
type LoadUnitFields = components["schemas"]["LoadUnitFields"];
type RegisterOptions = components["schemas"]["RegisterOptions"];
type LoadUnitType = components["schemas"]["LoadUnitType"];
type BodyType = components["schemas"]["BodyType"];
type CouplingType = components["schemas"]["CouplingType"];
type ModelCode = components["schemas"]["ModelCode"];
type Ownership = components["schemas"]["Ownership"];
type PowerSource = components["schemas"]["PowerSource"];

const LOAD_UNIT_TYPES: readonly LoadUnitType[] = ["trailer", "fixed_body"];
const BODY_TYPES: readonly BodyType[] = ["curtainsider", "mega", "side_opening", "box", "reefer"];
const COUPLING_TYPES: readonly CouplingType[] = ["semi_trailer", "full_trailer", "centre_axle_trailer"];
const OWNERSHIPS: readonly Ownership[] = ["own", "leased", "rented", "partner", "customer_owned"];
const POWER_SOURCES: readonly PowerSource[] = ["diesel", "electric", "hybrid"];
const THERMO_CODES: readonly ModelCode[] = ["FB", "FD", "FS"];

/** Model codes that fit a body (D75); a code never decides the features. */
export function modelCodesFor(body: BodyType): ModelCode[] {
  if (body === "reefer") return ["FB", "FD", "FS"];
  const codes: ModelCode[] = ["COIL"];
  if (body === "curtainsider") codes.unshift("CS");
  if (body === "mega") codes.unshift("MEGA");
  return codes;
}

/** Evaporator units, and so compartments, of a new reefer structure (D76). */
export function zoneCount(code: ModelCode | ""): number {
  return code === "FD" ? 2 : 1;
}

type TriState = "" | "yes" | "no";

interface Zone {
  temperature_min: string;
  temperature_max: string;
  independently_controlled: boolean;
}

interface Values {
  type: LoadUnitType;
  truck_id: string;
  carrier_id: string;
  registration: string;
  body_type: BodyType;
  coupling_type: CouplingType;
  model_code: ModelCode | "";
  internal_length_m: string;
  internal_width_m: string;
  internal_height_m: string;
  door_height_m: string;
  external_length_m: string;
  kingpin_from_front_m: string;
  external_height_m: string;
  external_width_m: string;
  ldm: string;
  pallet_places: string;
  kerb_weight_kg: string;
  max_gross_weight_kg: string;
  axles: string;
  xl_certified: boolean;
  coil_well: boolean;
  tir_cable: boolean;
  top_loading: boolean;
  tail_lift: boolean;
  side_doors: boolean;
  rail_craneable: boolean;
  partition_thickness_mm: string;
  partition_step_pallet_rows: string;
  min_pallets_front: string;
  min_pallets_rear: string;
  partition_max_rear_share: string;
  lashing_point_count: string;
  lashing_point_capacity_dan: string;
  load_lock_bars: string;
  anti_slip_mats: TriState;
  lashing_strap_count: string;
  lashing_strap_capacity_dan: string;
  lashing_strap_stf_dan: string;
  tail_lift_capacity_kg: string;
  pallet_jack: TriState;
  ownership: Ownership;
  lease_valid_from: string;
  lease_valid_until: string;
  has_reefer: boolean;
  unit_name: string;
  power_source: PowerSource;
  plug_in_capable: TriState;
  zones: Zone[];
}

type TextKey = { [K in keyof Values]: Values[K] extends string ? K : never }[keyof Values];
type BoolKey = { [K in keyof Values]: Values[K] extends boolean ? K : never }[keyof Values];

const EMPTY_ZONE: Zone = { temperature_min: "", temperature_max: "", independently_controlled: false };

export const EMPTY_LOAD_UNIT: Values = {
  type: "trailer",
  truck_id: "",
  carrier_id: "",
  registration: "",
  body_type: "curtainsider",
  coupling_type: "semi_trailer",
  model_code: "",
  internal_length_m: "",
  internal_width_m: "",
  internal_height_m: "",
  door_height_m: "",
  external_length_m: "",
  kingpin_from_front_m: "",
  external_height_m: "",
  external_width_m: "",
  ldm: "",
  pallet_places: "",
  kerb_weight_kg: "",
  max_gross_weight_kg: "",
  axles: "",
  xl_certified: false,
  coil_well: false,
  tir_cable: false,
  top_loading: false,
  tail_lift: false,
  side_doors: false,
  rail_craneable: false,
  partition_thickness_mm: "50",
  partition_step_pallet_rows: "1",
  min_pallets_front: "4",
  min_pallets_rear: "4",
  partition_max_rear_share: "",
  lashing_point_count: "",
  lashing_point_capacity_dan: "",
  load_lock_bars: "",
  anti_slip_mats: "",
  lashing_strap_count: "",
  lashing_strap_capacity_dan: "",
  lashing_strap_stf_dan: "",
  tail_lift_capacity_kg: "",
  pallet_jack: "",
  ownership: "own",
  lease_valid_from: "",
  lease_valid_until: "",
  has_reefer: false,
  unit_name: "",
  power_source: "diesel",
  plug_in_capable: "",
  zones: [],
};

function triState(value: boolean | null | undefined): TriState {
  return value === true ? "yes" : value === false ? "no" : "";
}

function fromTriState(value: TriState): boolean | null {
  return value === "" ? null : value === "yes";
}

function fromDetail(unit: LoadUnitDetail): Values {
  const reefer = unit.reefer;
  return {
    type: unit.type,
    truck_id: unit.truck_id ?? "",
    carrier_id: unit.carrier_id,
    registration: unit.registration,
    body_type: unit.body_type,
    coupling_type: unit.coupling_type ?? "semi_trailer",
    model_code: unit.model_code ?? "",
    internal_length_m: decimalText(unit.internal_length_m),
    internal_width_m: decimalText(unit.internal_width_m),
    internal_height_m: decimalText(unit.internal_height_m),
    door_height_m: decimalText(unit.door_height_m),
    external_length_m: decimalText(unit.external_length_m),
    kingpin_from_front_m: decimalText(unit.kingpin_from_front_m),
    external_height_m: decimalText(unit.external_height_m),
    external_width_m: decimalText(unit.external_width_m),
    ldm: decimalText(unit.ldm),
    pallet_places: integerText(unit.pallet_places),
    kerb_weight_kg: integerText(unit.kerb_weight_kg),
    max_gross_weight_kg: integerText(unit.max_gross_weight_kg),
    axles: integerText(unit.axles),
    xl_certified: unit.xl_certified,
    coil_well: unit.coil_well,
    tir_cable: unit.tir_cable,
    top_loading: unit.top_loading,
    tail_lift: unit.tail_lift,
    side_doors: unit.side_doors,
    rail_craneable: unit.rail_craneable,
    partition_thickness_mm: integerText(unit.partition_thickness_mm),
    partition_step_pallet_rows: integerText(unit.partition_step_pallet_rows),
    min_pallets_front: integerText(unit.min_pallets_front),
    min_pallets_rear: integerText(unit.min_pallets_rear),
    partition_max_rear_share: decimalText(unit.partition_max_rear_share),
    lashing_point_count: integerText(unit.lashing_point_count),
    lashing_point_capacity_dan: integerText(unit.lashing_point_capacity_dan),
    load_lock_bars: integerText(unit.load_lock_bars),
    anti_slip_mats: triState(unit.anti_slip_mats),
    lashing_strap_count: integerText(unit.lashing_strap_count),
    lashing_strap_capacity_dan: integerText(unit.lashing_strap_capacity_dan),
    lashing_strap_stf_dan: integerText(unit.lashing_strap_stf_dan),
    tail_lift_capacity_kg: integerText(unit.tail_lift_capacity_kg),
    pallet_jack: triState(unit.pallet_jack),
    ownership: unit.ownership,
    lease_valid_from: unit.lease_valid_from ?? "",
    lease_valid_until: unit.lease_valid_until ?? "",
    has_reefer: reefer != null,
    unit_name: reefer?.unit_name ?? "",
    power_source: reefer?.power_source ?? "diesel",
    plug_in_capable: triState(reefer?.plug_in_capable),
    zones: reefer
      ? reefer.compartments.map((c) => ({
          temperature_min: decimalText(c.temperature_min),
          temperature_max: decimalText(c.temperature_max),
          independently_controlled: c.independently_controlled,
        }))
      : unit.body_type === "reefer"
        ? // D76: an old reefer body without its machine gets empty zones to fill in.
          Array.from({ length: zoneCount(unit.model_code ?? "") }, () => EMPTY_ZONE)
        : [],
  };
}

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

/** Client-side check of the rules the API applies, so errors appear in the user's language. */
export function validateLoadUnit(values: Values): { errors: FieldErrors; body: LoadUnitFields | null } {
  const errors: FieldErrors = {};
  const required = "registers.errors.required" as const;
  const trailer = values.type === "trailer";
  const semi = trailer && values.coupling_type === "semi_trailer";

  const decimal = (field: TextKey, decimals: number, needed = false): string | null => {
    const value = normalizeDecimal(values[field]);
    if (value === null) {
      if (needed) errors[field] = required;
      return null;
    }
    if (!isDecimal(value, decimals) || Number(value) <= 0) errors[field] = "registers.errors.positiveDecimal";
    return value;
  };
  const integer = (field: TextKey, needed = false, min = 0): number | null => {
    const text = values[field].trim();
    if (text === "") {
      if (needed) errors[field] = required;
      return null;
    }
    const value = parseInteger(text);
    if (value === null || value < min) errors[field] = min > 0 ? "registers.errors.positiveInteger" : "registers.errors.wholeNumber";
    return value;
  };

  if (!values.registration.trim()) errors.registration = required;
  if (!values.carrier_id) errors.carrier_id = required;
  if (!trailer && !values.truck_id) errors.truck_id = required;

  const internalLength = decimal("internal_length_m", 2, true);
  const internalWidth = decimal("internal_width_m", 2, true);
  const internalHeight = decimal("internal_height_m", 2, true);
  const doorHeight = decimal("door_height_m", 2);
  const externalLength = trailer ? decimal("external_length_m", 2, true) : null;
  const kingpin = semi ? decimal("kingpin_from_front_m", 2) : null;
  if (kingpin !== null && externalLength !== null && !errors.kingpin_from_front_m && Number(kingpin) >= Number(externalLength)) {
    errors.kingpin_from_front_m = "registers.errors.kingpinBeyondLength";
  }
  const externalHeight = decimal("external_height_m", 2);
  const externalWidth = decimal("external_width_m", 2);
  const ldm = decimal("ldm", 2);
  const pallets = integer("pallet_places", values.model_code === "FD");
  const above = (a: string | null, b: string | null) => a !== null && b !== null && Number(a) > Number(b);
  if (!errors.door_height_m && above(doorHeight, internalHeight)) errors.door_height_m = "registers.errors.doorAboveSpace";
  if (!errors.external_height_m && above(internalHeight, externalHeight)) errors.external_height_m = "registers.errors.outsideBelowInside";
  if (!errors.external_width_m && above(internalWidth, externalWidth)) errors.external_width_m = "registers.errors.outsideBelowInside";
  const kerb = trailer ? integer("kerb_weight_kg", true, 1) : null;
  const gross = trailer ? integer("max_gross_weight_kg", true, 1) : null;
  const axles = trailer ? integer("axles", true, 1) : null;
  if (kerb !== null && gross !== null && gross < kerb) errors.max_gross_weight_kg = "registers.errors.grossBelowKerb";

  if (values.model_code === "FS" && !values.side_doors) errors.side_doors = "registers.errors.fsSideDoors";

  const fd = values.model_code === "FD";
  const thickness = integer("partition_thickness_mm", true, 1);
  const step = integer("partition_step_pallet_rows", true, 1);
  const minFront = integer("min_pallets_front", true);
  const minRear = integer("min_pallets_rear", true);
  const share = fd ? normalizeDecimal(values.partition_max_rear_share) : null;
  if (share !== null && (!isDecimal(share, 3) || Number(share) <= 0 || Number(share) > 1)) {
    errors.partition_max_rear_share = "registers.errors.shareRange";
  }

  const lashingCount = integer("lashing_point_count");
  const lashingCapacity = integer("lashing_point_capacity_dan", false, 1);
  const lockBars = integer("load_lock_bars");
  const strapCount = integer("lashing_strap_count");
  const strapCapacity = integer("lashing_strap_capacity_dan", false, 1);
  const strapStf = integer("lashing_strap_stf_dan", false, 1);
  const liftCapacity = values.tail_lift ? integer("tail_lift_capacity_kg", false, 1) : null;

  const leased = values.ownership === "leased" || values.ownership === "rented";
  if (leased && !values.lease_valid_from) errors.lease_valid_from = required;
  for (const field of ["lease_valid_from", "lease_valid_until"] as const) {
    if (values[field] && !DATE_RE.test(values[field])) errors[field] = "registers.errors.date";
  }
  if (leased && values.lease_valid_from && values.lease_valid_until && values.lease_valid_from > values.lease_valid_until) {
    errors.lease_valid_until = "registers.errors.leaseOrder";
  }

  // D76 (3.12.2026): every reefer body has its reefer unit.
  const reeferNeeded = values.body_type === "reefer";
  if (reeferNeeded && !values.unit_name.trim()) errors.unit_name = required;
  const zones = reeferNeeded
    ? values.zones.map((zone, index) => {
        const min = normalizeDecimal(zone.temperature_min);
        const max = normalizeDecimal(zone.temperature_max);
        const bad = (v: string | null) => v === null || !/^-?\d+(\.\d)?$/.test(v);
        if (bad(min)) errors[`zone${String(index)}_min`] = "registers.errors.temperature";
        if (bad(max)) errors[`zone${String(index)}_max`] = "registers.errors.temperature";
        if (!bad(min) && !bad(max) && Number(min) > Number(max)) errors[`zone${String(index)}_max`] = "registers.errors.temperatureOrder";
        return { temperature_min: min ?? "", temperature_max: max ?? "", independently_controlled: zone.independently_controlled };
      })
    : [];

  if (
    Object.keys(errors).length > 0 ||
    internalLength === null ||
    internalWidth === null ||
    internalHeight === null ||
    thickness === null ||
    step === null ||
    minFront === null ||
    minRear === null
  ) {
    return { errors, body: null };
  }
  return {
    errors,
    body: {
      type: values.type,
      truck_id: trailer ? null : values.truck_id,
      carrier_id: values.carrier_id,
      registration: values.registration,
      body_type: values.body_type,
      coupling_type: trailer ? values.coupling_type : null,
      model_code: values.model_code || null,
      internal_length_m: internalLength,
      internal_width_m: internalWidth,
      internal_height_m: internalHeight,
      door_height_m: doorHeight,
      external_length_m: externalLength,
      kingpin_from_front_m: kingpin,
      external_height_m: externalHeight,
      external_width_m: externalWidth,
      ldm,
      pallet_places: pallets,
      kerb_weight_kg: kerb,
      max_gross_weight_kg: gross,
      axles,
      xl_certified: values.xl_certified,
      coil_well: values.coil_well,
      tir_cable: values.tir_cable,
      top_loading: values.top_loading,
      tail_lift: values.tail_lift,
      side_doors: values.side_doors,
      rail_craneable: trailer && values.rail_craneable,
      partition_thickness_mm: thickness,
      partition_step_pallet_rows: step,
      min_pallets_front: minFront,
      min_pallets_rear: minRear,
      partition_max_rear_share: share,
      lashing_point_count: lashingCount,
      lashing_point_capacity_dan: lashingCapacity,
      load_lock_bars: lockBars,
      anti_slip_mats: fromTriState(values.anti_slip_mats),
      lashing_strap_count: strapCount,
      lashing_strap_capacity_dan: strapCapacity,
      lashing_strap_stf_dan: strapStf,
      tail_lift_capacity_kg: liftCapacity,
      pallet_jack: fromTriState(values.pallet_jack),
      ownership: values.ownership,
      lease_valid_from: leased ? values.lease_valid_from || null : null,
      lease_valid_until: leased ? values.lease_valid_until || null : null,
      reefer: reeferNeeded
        ? {
            unit_name: values.unit_name.trim(),
            power_source: values.power_source,
            plug_in_capable: fromTriState(values.plug_in_capable),
            compartments: zones,
          }
        : null,
    },
  };
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="edit-section">
      <legend>{title}</legend>
      <div className="edit-grid">{children}</div>
    </fieldset>
  );
}

/** Add (unitId null) or edit a trailer or fixed body (register part 2a). */
export function LoadUnitForm({
  unitId,
  onSaved,
  onClose,
}: {
  unitId: string | null;
  onSaved: () => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [values, setValues] = useState<Values>(EMPTY_LOAD_UNIT);
  const [options, setOptions] = useState<RegisterOptions | null>(null);
  const [current, setCurrent] = useState<LoadUnitDetail | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<ErrorKey | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      const [opts, detail] = await Promise.all([
        api.GET("/register-options"),
        unitId ? api.GET("/load-units/{unit_id}", { params: { path: { unit_id: unitId } } }) : null,
      ]);
      if (cancelled) return;
      if (!opts.data || (detail && !detail.data)) {
        setLoadFailed(true);
        return;
      }
      setOptions(opts.data);
      if (detail?.data) {
        setCurrent(detail.data);
        setValues(fromDetail(detail.data));
      }
    };
    load().catch(() => {
      if (!cancelled) setLoadFailed(true);
    });
    return () => {
      cancelled = true;
    };
  }, [unitId]);

  const set = <K extends keyof Values>(field: K, value: Values[K]) => {
    setValues((old) => ({ ...old, [field]: value }));
  };

  const setModelCode = (code: ModelCode | "") => {
    setValues((old) => {
      const count = old.body_type === "reefer" ? zoneCount(code) : 0;
      const zones = Array.from({ length: count }, (_, i) => old.zones[i] ?? EMPTY_ZONE);
      return { ...old, model_code: code, zones, has_reefer: count > 0 };
    });
  };

  const setZone = (index: number, patch: Partial<Zone>) => {
    setValues((old) => ({
      ...old,
      zones: old.zones.map((zone, i) => (i === index ? { ...zone, ...patch } : zone)),
    }));
  };

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const { errors: found, body } = validateLoadUnit(values);
    setErrors(found);
    if (!body) {
      setFormError("registers.errors.checkFields");
      return;
    }
    setBusy(true);
    setFormError(null);
    try {
      // The type is fixed after creation (the API refuses it in a PATCH).
      const patch: Omit<LoadUnitFields, "type"> & { type?: LoadUnitType } = { ...body };
      delete patch.type;
      const result = unitId
        ? await api.PATCH("/load-units/{unit_id}", { params: { path: { unit_id: unitId } }, body: patch })
        : await api.POST("/load-units", { body });
      if (result.data) {
        onSaved();
        return;
      }
      const failure = saveFailure(result.response.status, result.error);
      setErrors(failure.fields);
      setFormError(failure.message);
    } catch {
      setFormError("registers.errors.saveFailed");
    } finally {
      setBusy(false);
    }
  };

  const trailer = values.type === "trailer";
  const semi = trailer && values.coupling_type === "semi_trailer";
  const fd = values.model_code === "FD";
  // Editing keeps the reefer structure (D76): body and thermo model are fixed for reefer units.
  const structureLocked = current !== null && (current.body_type === "reefer" || THERMO_CODES.includes(current.model_code as ModelCode));
  const showReefer = values.body_type === "reefer";

  const carrierOptions = (options?.carriers ?? []).map((c) => ({ value: c.id, label: c.name }));
  if (current && !carrierOptions.some((o) => o.value === current.carrier_id)) {
    carrierOptions.push({ value: current.carrier_id, label: current.carrier_name });
  }
  const hostOptions = (options?.body_hosts ?? [])
    .filter((h) => h.carrier_id === values.carrier_id && (!h.has_body || h.id === current?.truck_id))
    .map((h) => ({ value: h.id, label: h.name }));
  if (current?.truck_id && !hostOptions.some((o) => o.value === current.truck_id)) {
    hostOptions.push({ value: current.truck_id, label: current.truck_registration ?? "" });
  }

  const text = (
    field: TextKey,
    label: string,
    extra: { required?: boolean; inputMode?: "decimal" | "numeric"; hint?: string; maxLength?: number } = {},
  ) => (
    <TextField
      label={label}
      value={values[field]}
      error={errors[field]}
      {...extra}
      onChange={(v) => {
        set(field, v);
      }}
    />
  );
  const check = (field: BoolKey, label: string) => (
    <CheckField
      label={label}
      checked={values[field]}
      onChange={(v) => {
        set(field, v);
      }}
    />
  );

  return (
    <EditPanel title={unitId ? t("registers.form.editLoadUnit") : t("registers.form.addLoadUnit")} onClose={onClose}>
      {loadFailed ? (
        <p role="alert" className="register-error edit-body">
          {t("registers.errors.loadFailed")}
        </p>
      ) : !options ? (
        <p role="status" className="muted edit-body">
          {t("registers.loading")}
        </p>
      ) : (
        <form className="edit-form" noValidate onSubmit={(event) => void submit(event)}>
          <div className="edit-body">
            <Section title={t("registers.form.sections.basic")}>
              {!unitId && (
                <SelectField
                  label={t("registers.columns.type")}
                  required
                  value={values.type}
                  options={LOAD_UNIT_TYPES.map((v) => ({ value: v, label: t(`registers.loadUnitType.${v}`) }))}
                  onChange={(v) => {
                    set("type", v === "fixed_body" ? "fixed_body" : "trailer");
                  }}
                />
              )}
              {text("registration", t("registers.columns.registration"), { required: true, maxLength: 30 })}
              <SelectField
                label={t("registers.columns.carrier")}
                required
                value={values.carrier_id}
                options={carrierOptions}
                emptyLabel={t("registers.form.choose")}
                error={errors.carrier_id}
                onChange={(v) => {
                  set("carrier_id", v);
                }}
              />
              {!trailer && (
                <SelectField
                  label={t("registers.columns.truck")}
                  required
                  value={values.truck_id}
                  options={hostOptions}
                  emptyLabel={t("registers.form.choose")}
                  hint={t("registers.form.truckHint")}
                  error={errors.truck_id}
                  onChange={(v) => {
                    set("truck_id", v);
                  }}
                />
              )}
              {structureLocked ? (
                <TextField label={t("registers.columns.bodyType")} value={t(`registers.bodyType.${values.body_type}`)} disabled onChange={() => undefined} hint={t("registers.form.structureLocked")} />
              ) : (
                <SelectField
                  label={t("registers.columns.bodyType")}
                  required
                  value={values.body_type}
                  options={BODY_TYPES.map((v) => ({ value: v, label: t(`registers.bodyType.${v}`) }))}
                  onChange={(v) => {
                    const body = BODY_TYPES.find((b) => b === v) ?? "curtainsider";
                    // D76: a reefer body always has its reefer unit (one zone until a code says more).
                    const reefer = body === "reefer";
                    setValues((old) => ({
                      ...old,
                      body_type: body,
                      model_code: "",
                      zones: reefer ? [EMPTY_ZONE] : [],
                      has_reefer: reefer,
                    }));
                  }}
                />
              )}
              {structureLocked && THERMO_CODES.includes(values.model_code as ModelCode) ? (
                <TextField label={t("registers.form.modelCode")} value={values.model_code} disabled onChange={() => undefined} />
              ) : (
                <SelectField
                  label={t("registers.form.modelCode")}
                  value={values.model_code}
                  options={modelCodesFor(values.body_type).map((v) => ({ value: v, label: t(`registers.modelCode.${v}`) }))}
                  emptyLabel={t("registers.form.noModelCode")}
                  hint={t("registers.form.modelCodeHint")}
                  onChange={(v) => {
                    setModelCode(modelCodesFor(values.body_type).find((c) => c === v) ?? "");
                  }}
                />
              )}
              {trailer && (
                <SelectField
                  label={t("registers.form.couplingType")}
                  required
                  value={values.coupling_type}
                  options={COUPLING_TYPES.map((v) => ({ value: v, label: t(`registers.couplingType.${v}`) }))}
                  onChange={(v) => {
                    set("coupling_type", COUPLING_TYPES.find((c) => c === v) ?? "semi_trailer");
                  }}
                />
              )}
            </Section>

            <Section title={t("registers.form.sections.dimensions")}>
              {text("internal_length_m", t("registers.columns.internalLength"), { required: true, inputMode: "decimal" })}
              {text("internal_width_m", t("registers.form.internalWidth"), { required: true, inputMode: "decimal" })}
              {text("internal_height_m", t("registers.form.internalHeight"), { required: true, inputMode: "decimal" })}
              {text("door_height_m", t("registers.form.doorHeight"), { inputMode: "decimal" })}
              {text("ldm", t("registers.columns.ldm"), { inputMode: "decimal" })}
              {text("pallet_places", t("registers.form.eurPalletPlaces"), { inputMode: "numeric", required: fd })}
              {trailer &&
                text("external_length_m", t("registers.form.externalLength"), {
                  required: true,
                  inputMode: "decimal",
                  hint: values.coupling_type === "semi_trailer" ? undefined : t("registers.form.externalLengthHint"),
                })}
              {semi && text("kingpin_from_front_m", t("registers.form.kingpin"), { inputMode: "decimal" })}
              {text("external_height_m", t("registers.form.externalHeight"), { inputMode: "decimal" })}
              {text("external_width_m", t("registers.form.externalWidth"), { inputMode: "decimal" })}
              {trailer && text("kerb_weight_kg", t("registers.form.kerbWeight"), { required: true, inputMode: "numeric" })}
              {trailer && text("max_gross_weight_kg", t("registers.columns.maxGross"), { required: true, inputMode: "numeric" })}
              {trailer && text("axles", t("registers.columns.axles"), { required: true, inputMode: "numeric" })}
              {!trailer && <p className="edit-hint edit-wide">{t("registers.form.fixedBodyVehicleHint")}</p>}
            </Section>

            <Section title={t("registers.form.sections.equipment")}>
              {check("xl_certified", t("registers.form.xlCertified"))}
              {check("tail_lift", t("registers.features.tailLift"))}
              {values.tail_lift && text("tail_lift_capacity_kg", t("registers.form.tailLiftCapacity"), { inputMode: "numeric" })}
              <SelectField
                label={t("registers.form.palletJack")}
                value={values.pallet_jack}
                options={[
                  { value: "yes", label: t("registers.yes") },
                  { value: "no", label: t("registers.no") },
                ]}
                emptyLabel={t("registers.form.unknown")}
                onChange={(v) => {
                  set("pallet_jack", v === "yes" || v === "no" ? v : "");
                }}
              />
              {check("side_doors", t("registers.features.sideDoors"))}
              {check("coil_well", t("registers.form.coilWell"))}
              {check("top_loading", t("registers.form.topLoading"))}
              {check("tir_cable", t("registers.form.tirCable"))}
              {trailer && check("rail_craneable", t("registers.form.railCraneable"))}
              {errors.side_doors && <p className="edit-field-error edit-wide">{t(errors.side_doors)}</p>}
            </Section>

            <Section title={t("registers.form.sections.securing")}>
              {text("lashing_point_count", t("registers.form.lashingPoints"), { inputMode: "numeric" })}
              {text("lashing_point_capacity_dan", t("registers.form.lashingCapacity"), { inputMode: "numeric" })}
              {text("load_lock_bars", t("registers.form.loadLockBars"), { inputMode: "numeric" })}
              {text("lashing_strap_count", t("registers.form.lashingStraps"), { inputMode: "numeric" })}
              {text("lashing_strap_capacity_dan", t("registers.form.lashingStrapCapacity"), { inputMode: "numeric" })}
              {text("lashing_strap_stf_dan", t("registers.form.lashingStrapStf"), {
                inputMode: "numeric",
                hint: t("registers.form.lashingStrapStfHint"),
              })}
              <SelectField
                label={t("registers.form.antiSlipMats")}
                value={values.anti_slip_mats}
                options={[
                  { value: "yes", label: t("registers.yes") },
                  { value: "no", label: t("registers.no") },
                ]}
                emptyLabel={t("registers.form.unknown")}
                onChange={(v) => {
                  set("anti_slip_mats", v === "yes" || v === "no" ? v : "");
                }}
              />
              <p className="edit-hint edit-wide">{t("registers.form.securingHint")}</p>
            </Section>

            {showReefer && (
              <Section title={t("registers.form.sections.reefer")}>
                {text("unit_name", t("registers.form.reeferName"), { required: true, maxLength: 100 })}
                <SelectField
                  label={t("registers.form.powerSource")}
                  required
                  value={values.power_source}
                  options={POWER_SOURCES.map((v) => ({ value: v, label: t(`registers.powerSource.${v}`) }))}
                  onChange={(v) => {
                    set("power_source", POWER_SOURCES.find((p) => p === v) ?? "diesel");
                  }}
                />
                <SelectField
                  label={t("registers.form.plugInCapable")}
                  hint={t("registers.form.plugInHint")}
                  value={values.plug_in_capable}
                  options={[
                    { value: "yes", label: t("registers.yes") },
                    { value: "no", label: t("registers.no") },
                  ]}
                  emptyLabel={t("registers.form.unknown")}
                  onChange={(v) => {
                    set("plug_in_capable", v === "yes" || v === "no" ? v : "");
                  }}
                />
                {fd && <p className="edit-hint edit-wide">{t("registers.form.fdZonesHint")}</p>}
                {values.zones.map((zone, index) => (
                  <fieldset key={index} className="edit-zone edit-wide">
                    <legend>
                      {t("registers.form.zone", {
                        number: index + 1,
                        unit: t(index === 0 ? "registers.form.evaporatorFront" : "registers.form.evaporatorRear"),
                      })}
                    </legend>
                    <TextField
                      label={t("registers.form.temperatureMin")}
                      inputMode="decimal"
                      value={zone.temperature_min}
                      error={errors[`zone${String(index)}_min`]}
                      onChange={(v) => {
                        setZone(index, { temperature_min: v });
                      }}
                    />
                    <TextField
                      label={t("registers.form.temperatureMax")}
                      inputMode="decimal"
                      value={zone.temperature_max}
                      error={errors[`zone${String(index)}_max`]}
                      onChange={(v) => {
                        setZone(index, { temperature_max: v });
                      }}
                    />
                  </fieldset>
                ))}
              </Section>
            )}

            {fd && (
              <Section title={t("registers.form.sections.partition")}>
                {text("partition_thickness_mm", t("registers.form.partitionThickness"), { required: true, inputMode: "numeric" })}
                {text("partition_step_pallet_rows", t("registers.form.partitionStep"), { required: true, inputMode: "numeric" })}
                {text("min_pallets_front", t("registers.form.minPalletsFront"), { required: true, inputMode: "numeric" })}
                {text("min_pallets_rear", t("registers.form.minPalletsRear"), { required: true, inputMode: "numeric" })}
                {text("partition_max_rear_share", t("registers.form.maxRearShare"), { inputMode: "decimal", hint: t("registers.form.maxRearShareHint") })}
              </Section>
            )}

            <Section title={t("registers.form.sections.ownership")}>
              <SelectField
                label={t("registers.columns.ownership")}
                required
                value={values.ownership}
                options={OWNERSHIPS.map((v) => ({ value: v, label: t(`registers.ownership.${v}`) }))}
                onChange={(v) => {
                  set("ownership", OWNERSHIPS.find((o) => o === v) ?? "own");
                }}
              />
              {(values.ownership === "leased" || values.ownership === "rented") && (
                <>
                  {text("lease_valid_from", t("registers.form.leaseFrom"), { required: true, hint: t("registers.form.dateHint") })}
                  {text("lease_valid_until", t("registers.form.leaseUntil"), { hint: t("registers.form.dateHint") })}
                </>
              )}
            </Section>
          </div>
          <FormFooter error={formError} busy={busy} onCancel={onClose} />
        </form>
      )}
    </EditPanel>
  );
}

export type { Values as LoadUnitValues };

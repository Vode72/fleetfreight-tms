import type { components } from "../../api/schema";
import { parseClock, parseClockRange } from "./times";

/**
 * The order form's state and its conversions (2C-1c-2, D130, D138). Pure functions: the detail
 * becomes a form, the form becomes the API's `OrderIn`. Numbers stay strings until they are sent:
 * decimals (weights, LDM, the declared value, which is money) travel as decimal strings, never as
 * floats (CLAUDE.md rule 3). Nothing here validates the order: the findings are the server's.
 */

type Schemas = components["schemas"];
export type OrderDetail = Schemas["OrderDetail"];
export type OrderInput = Schemas["OrderIn"];
export type Finding = Schemas["Finding"];
export type LoadType = Schemas["LoadType"];
export type OrderType = Schemas["OrderType"];
export type TimeType = Schemas["TimeType"];
export type PalletType = Schemas["PalletType"];
export type FreightTerms = Schemas["FreightTerms"];
export type Incoterm = Schemas["Incoterm"];
export type PayerSource = Schemas["PayerSource"];
export type DepartmentSource = Schemas["DepartmentSource"];
export type GoodsCategory = Schemas["GoodsCategory"];
export type HighValueCategory = Schemas["HighValueCategory"];
export type InstructionVisibility = Schemas["InstructionVisibility"];

export const ORDER_TYPES: readonly OrderType[] = ["goods", "empty_load_unit", "maintenance", "washing", "inspection", "transfer"];
export const LOAD_TYPES: readonly LoadType[] = ["FTL", "PTL", "LTL"];
export const TIME_TYPES: readonly TimeType[] = ["FIX", "TERMIN", "ETA", "TO_BE_AGREED"];
export const PALLET_TYPES: readonly PalletType[] = ["EUR", "FIN", "OTHER"];
/** The list of `domain.orders.PackageType` (D149); backend/tests/test_domain_payer.py compares them. */
export const PACKAGE_TYPES = [
  "pallet",
  "box",
  "wooden_box",
  "bundle",
  "roll",
  "drum",
  "ibc",
  "big_bag",
  "sack",
  "roll_container",
  "piece",
  "other",
] as const;
/** The sea terms come last: they are rare in road transport (D149). */
export const INCOTERMS: readonly Incoterm[] = ["EXW", "FCA", "CPT", "CIP", "DAP", "DPU", "DDP", "FAS", "FOB", "CFR", "CIF"];
/** The terms whose place is where the goods are delivered: it follows the delivery city (D149). */
const DELIVERED_TERMS: readonly string[] = ["DAP", "DPU", "DDP"];
/** The terms whose place is where the goods leave; the place of the others is a destination. */
const ORIGIN_TERMS: readonly string[] = ["EXW", "FCA", "FAS", "FOB"];
/** Incoterms 2020 is the only version stored (D140). */
export const INCOTERM_VERSION = "2020";
/**
 * The side that pays the main carriage under an Incoterm, to show the freight terms while
 * editing before the save (D140). The server suggests the payer in `domain.payer` and its value
 * is the one shown once saved; sea terms give no side.
 * backend/tests/test_domain_payer.py checks that this table matches the rule on all 11 codes.
 */
const INCOTERM_PAYER_SIDE: Partial<Record<Incoterm, "seller" | "buyer">> = {
  EXW: "buyer",
  FCA: "buyer",
  CPT: "seller",
  CIP: "seller",
  DAP: "seller",
  DPU: "seller",
  DDP: "seller",
};

/**
 * As `domain.payer.freight_terms_for` (D140, 21.12.2026): the freight terms follow the payer.
 * Third party only with both parties on the order: with one missing, the payer may be it. A paying
 * company (D142) has its party's terms: `payer` is then the party.
 */
export function freightTermsFor(payer: string | null, shipper: string | null, consignee: string | null): FreightTerms | null {
  if (payer === null) return null;
  if (payer === shipper) return "prepaid";
  if (payer === consignee) return "collect";
  if (shipper === null || consignee === null) return null;
  return "third_party";
}

/**
 * The freight terms the form's values give before the save: from the payer chosen by hand, or
 * from the payer the server would suggest (the Incoterm's side, else the orderer). An order
 * without goods and an internal one (the orderer is the own company, read from the customer's
 * type as the server reads it) have none, as `domain.payer.carries_freight_terms`. A payer that is
 * neither the shipper nor the consignee may be their paying company (D142); only the server knows,
 * so its terms are shown once saved.
 */
export function formFreightTerms(form: OrderForm): FreightTerms | null {
  if (form.order_type !== "goods" || form.customer?.own_company === true) return null;
  const shipper = form.shipper?.id ?? null;
  const consignee = form.consignee?.id ?? null;
  const knownTerms = (payer: string | null) => {
    const terms = freightTermsFor(payer, shipper, consignee);
    return terms === "third_party" ? null : terms;
  };
  // as `apply_derived_payer`: a manual source without a payer takes the suggestion
  if (form.payer_source === "manual" && form.payer) {
    return knownTerms(form.payer.id);
  }
  const side = form.incoterm_code !== "" ? INCOTERM_PAYER_SIDE[form.incoterm_code] : undefined;
  const payer = side === undefined ? (form.customer?.id ?? null) : side === "seller" ? shipper : consignee;
  return knownTerms(payer);
}
export const GOODS_CATEGORIES: readonly GoodsCategory[] = ["food", "feed", "medicine", "chemical", "general"];
export const HIGH_VALUE_CATEGORIES: readonly HighValueCategory[] = ["alcohol", "tobacco", "electronics", "pharmaceuticals", "valuables"];
/** Requirements for the load unit (D36, D139), shown together under Requirements. */
export const LOAD_UNIT_REQUIREMENTS = ["pickup_tail_lift", "delivery_tail_lift", "xl_certified", "coil_well", "tir_cable", "top_loading"] as const;
/** Every boolean requirement of the order: the load unit's, and the order's own: customs (D48) and the notice before
 * the delivery (I110). */
export const REQUIREMENTS = [...LOAD_UNIT_REQUIREMENTS, "customs_required", "delivery_notice_required"] as const;
/** Ticking Mega fills in a mega trailer's internal height (D139: no mega flag, D75). */
export const MEGA_HEIGHT_M = "3.00";

/** Whether a stored minimum internal height is a mega trailer's own, so it reads "Mega" alone. */
export function isMegaHeight(value: string): boolean {
  return /^3(\.0*)?$/.test(value.trim());
}
export type Requirement = (typeof REQUIREMENTS)[number];

/** A chosen row as the form shows it. */
export type NamedChoice = components["schemas"]["NamedRef"];

/** A customer as the form shows it: the flags are hints (D138: the payer's flags decide). */
export interface CustomerChoice {
  id: string;
  name: string;
  archived: boolean;
  po_required: boolean;
  customer_reference_required: boolean;
  /** The own company: its orders are internal (D54) and carry no freight terms (D140). */
  own_company: boolean;
}

export interface ContactChoice {
  id: string;
  name: string;
  archived: boolean;
  /** Told when the contact was just searched or added. */
  role?: Schemas["ContactRole"];
}

/** "Demo Laine (Coordinator)". */
export function contactName(row: { name: string; title: string | null }): string {
  return row.title ? `${row.name} (${row.title})` : row.name;
}

/** A place with its flags (D120, D138) and time zone: windows are local times there (D80). */
export interface PlaceChoice {
  id: string;
  name: string;
  archived: boolean;
  city: string | null;
  country: string;
  timezone: string;
  booking_required: boolean;
  requires_pickup_reference: boolean;
  requires_delivery_reference: boolean;
  /** Street address, postal code and type: known only for a place just found by search. */
  address?: string | null;
  postal_code?: string | null;
  type?: string;
}

export interface WindowDraft {
  earliest_date: string;
  earliest_time: string;
  latest_date: string;
  latest_time: string;
  /** False: the latest date follows the earliest one (D149). Form state only, never sent. */
  latest_by_hand: boolean;
}

export interface LineDraft {
  /** Stable React key; `id` is the saved line's id (null: a new line). */
  key: string;
  id: string | null;
  description: string;
  package_type: string;
  quantity: string;
  inner_quantity: string;
  inner_package_type: string;
  pallet_type: PalletType | "";
  length_cm: string;
  width_cm: string;
  height_cm: string;
  weight_kg: string;
  volume_m3: string;
  declared_ldm: string;
  declared_pallet_places: string;
  stackable: boolean;
  marks: string;
  odour_emitting: boolean;
  odour_sensitive: boolean;
}

export interface DangerousGoodDraft {
  key: string;
  id: string | null;
  /** Index of the goods line it belongs to ("" = the order as a whole). */
  line_index: string;
  un_number: string;
  proper_shipping_name: string;
  hazard_class: string;
  /** Comma-separated classes as typed, e.g. "6.1, 8". */
  subsidiary_hazards: string;
  packing_group: string;
  package_count: string;
  package_type: string;
  quantity: string;
  quantity_unit: string;
  transport_category: string;
  tunnel_code: string;
  environmentally_hazardous: boolean;
  limited_quantity: boolean;
  excepted_quantity: boolean;
}

export interface TemperatureDraft {
  temp_setpoint_c: string;
  temp_min_c: string;
  temp_max_c: string;
  temp_tolerance_min: string;
  precool_required: boolean;
  gdp: boolean;
}

export interface OrderForm {
  order_type: OrderType;
  load_type: LoadType | "";
  customer: CustomerChoice | null;
  contact: ContactChoice | null;
  payer: CustomerChoice | null;
  /** Anything but "manual" follows the server's suggestion (D140). */
  payer_source: PayerSource;
  department: NamedChoice | null;
  /** "manual": chosen by hand; else the server's suggestion, or none yet (D141). */
  department_source: DepartmentSource | null;
  shipper: CustomerChoice | null;
  consignee: CustomerChoice | null;
  pickup_location: PlaceChoice | null;
  delivery_location: PlaceChoice | null;
  pickup: WindowDraft;
  delivery: WindowDraft;
  delivery_time_type: TimeType | "";
  customer_reference: string;
  po_number: string;
  pickup_reference: string;
  delivery_reference: string;
  incoterm_code: Incoterm | "";
  incoterm_place: string;
  /** False: a delivered term's place follows the delivery city (D149). Form state only. */
  incoterm_place_by_hand: boolean;
  goods_category: GoodsCategory | "";
  high_value_category: HighValueCategory | "";
  requirements: Record<Requirement, boolean>;
  /** The Mega checkbox: form state only, never sent (D139); ticked when a height is given. */
  mega: boolean;
  min_internal_height_m: string;
  declared_amount: string;
  declared_currency: string;
  note_internal: string;
  note_carrier: string;
  note_freight_exchange: string;
  pickup_instruction: string;
  pickup_instruction_visibility: InstructionVisibility;
  delivery_instruction: string;
  delivery_instruction_visibility: InstructionVisibility;
  lines: LineDraft[];
  dangerous_goods: DangerousGoodDraft[];
  temperature: TemperatureDraft | null;
}

let keySeq = 0;
function newKey(): string {
  keySeq += 1;
  return `k${String(keySeq)}`;
}

const text = (value: string | null | undefined): string => value ?? "";
const num = (value: number | string | null | undefined): string => (value === null || value === undefined ? "" : String(value));
/** "06:00:00" → "06:00" for a time input. */
const clock = (value: string | null): string => (value ? value.slice(0, 5) : "");

function windowDraft(value: OrderDetail["pickup"], draft: boolean): WindowDraft {
  return {
    earliest_date: text(value.earliest_date),
    earliest_time: clock(value.earliest_time),
    latest_date: text(value.latest_date),
    latest_time: clock(value.latest_time),
    // A draft's window of one day moves as one; a longer one was meant so. A confirmed order's
    // latest date is agreed with the customer: it never moves by itself.
    latest_by_hand: !draft || (value.latest_date !== null && value.latest_date !== value.earliest_date),
  };
}

export const EMPTY_WINDOW: WindowDraft = { earliest_date: "", earliest_time: "", latest_date: "", latest_time: "", latest_by_hand: false };

/** The latest date follows the earliest one until it is changed by hand (D149). */
export function withWindowValue(window: WindowDraft, name: keyof Omit<WindowDraft, "latest_by_hand">, value: string): WindowDraft {
  const next = { ...window, [name]: value };
  if (name === "latest_date") next.latest_by_hand = true;
  if (name === "earliest_date" && !window.latest_by_hand) next.latest_date = value;
  return next;
}

/** The typed times as clock times; a range fills both. An unclear text stays as it was typed. */
export function withTimesRead(window: WindowDraft): WindowDraft {
  const range = parseClockRange(window.earliest_time) ?? parseClockRange(window.latest_time);
  if (range) return { ...window, earliest_time: range[0], latest_time: range[1] };
  return {
    ...window,
    earliest_time: parseClock(window.earliest_time) ?? window.earliest_time,
    latest_time: parseClock(window.latest_time) ?? window.latest_time,
  };
}

function followingPlace(code: Incoterm | "", delivery: PlaceChoice | null): string {
  return DELIVERED_TERMS.includes(code) ? (delivery?.city ?? "") : "";
}

/** The form as compared for unsaved changes: the "by hand" marks alone are no change. */
export function formSnapshot(form: OrderForm): string {
  return JSON.stringify(form, (key, value: unknown) => (key.endsWith("_by_hand") ? undefined : value));
}

/** A new delivery term: a place that followed the delivery city follows it still, or goes. A place
 * given by hand stays only while the term names a place at the same end of the transport. */
export function withIncoterm(form: OrderForm, code: Incoterm | ""): OrderForm {
  // A place belongs to a term (D140): no term, no place.
  if (code === "") return { ...form, incoterm_code: code, incoterm_place: "", incoterm_place_by_hand: false };
  const sameEnd = form.incoterm_code === "" || ORIGIN_TERMS.includes(form.incoterm_code) === ORIGIN_TERMS.includes(code);
  if (form.incoterm_place_by_hand && sameEnd) return { ...form, incoterm_code: code };
  return {
    ...form,
    incoterm_code: code,
    incoterm_place: followingPlace(code, form.delivery_location),
    incoterm_place_by_hand: false,
  };
}

export function withDeliveryPlace(form: OrderForm, place: PlaceChoice | null): OrderForm {
  const next = { ...form, delivery_location: place };
  if (form.incoterm_place_by_hand || !DELIVERED_TERMS.includes(form.incoterm_code)) return next;
  return { ...next, incoterm_place: followingPlace(form.incoterm_code, place) };
}

export function emptyLine(): LineDraft {
  return {
    key: newKey(),
    id: null,
    description: "",
    package_type: "",
    quantity: "",
    inner_quantity: "",
    inner_package_type: "",
    pallet_type: "",
    length_cm: "",
    width_cm: "",
    height_cm: "",
    weight_kg: "",
    volume_m3: "",
    declared_ldm: "",
    declared_pallet_places: "",
    stackable: false,
    marks: "",
    odour_emitting: false,
    odour_sensitive: false,
  };
}

export function emptyDangerousGood(): DangerousGoodDraft {
  return {
    key: newKey(),
    id: null,
    line_index: "",
    un_number: "",
    proper_shipping_name: "",
    hazard_class: "",
    subsidiary_hazards: "",
    packing_group: "",
    package_count: "",
    package_type: "",
    quantity: "",
    quantity_unit: "",
    transport_category: "",
    tunnel_code: "",
    environmentally_hazardous: false,
    limited_quantity: false,
    excepted_quantity: false,
  };
}

export function emptyTemperature(): TemperatureDraft {
  return { temp_setpoint_c: "", temp_min_c: "", temp_max_c: "", temp_tolerance_min: "", precool_required: false, gdp: false };
}

const NO_REQUIREMENTS: Record<Requirement, boolean> = {
  pickup_tail_lift: false,
  delivery_tail_lift: false,
  xl_certified: false,
  coil_well: false,
  tir_cable: false,
  top_loading: false,
  customs_required: false,
  delivery_notice_required: false,
};

/** A blank form for a new order (Luonti tyhjästä, D130). */
export function emptyForm(): OrderForm {
  return {
    order_type: "goods",
    load_type: "",
    customer: null,
    contact: null,
    payer: null,
    payer_source: "order_rule",
    department: null,
    department_source: null,
    shipper: null,
    consignee: null,
    pickup_location: null,
    delivery_location: null,
    pickup: { ...EMPTY_WINDOW },
    delivery: { ...EMPTY_WINDOW },
    delivery_time_type: "",
    customer_reference: "",
    po_number: "",
    pickup_reference: "",
    delivery_reference: "",
    incoterm_code: "",
    incoterm_place: "",
    incoterm_place_by_hand: false,
    goods_category: "",
    high_value_category: "",
    requirements: { ...NO_REQUIREMENTS },
    mega: false,
    min_internal_height_m: "",
    declared_amount: "",
    declared_currency: "",
    note_internal: "",
    note_carrier: "",
    note_freight_exchange: "",
    pickup_instruction: "",
    pickup_instruction_visibility: "print",
    delivery_instruction: "",
    delivery_instruction_visibility: "print",
    lines: [emptyLine()],
    dangerous_goods: [],
    temperature: null,
  };
}

/** The saved order as a form: every value the API returned, so an unchanged save changes nothing. */
export function formFromDetail(order: OrderDetail): OrderForm {
  const { names } = order;
  return {
    order_type: order.order_type,
    load_type: order.load_type ?? "",
    customer: names.customer,
    contact: names.contact,
    payer: names.payer,
    payer_source: order.payer_source,
    department: names.department,
    department_source: order.department_source,
    shipper: names.shipper,
    consignee: names.consignee,
    pickup_location: names.pickup_location,
    delivery_location: names.delivery_location,
    pickup: windowDraft(order.pickup, order.status === "draft"),
    delivery: windowDraft(order.delivery, order.status === "draft"),
    delivery_time_type: order.delivery_time_type ?? "",
    customer_reference: text(order.customer_reference),
    po_number: text(order.po_number),
    pickup_reference: text(order.pickup_reference),
    delivery_reference: text(order.delivery_reference),
    incoterm_code: order.incoterm_code ?? "",
    incoterm_place: text(order.incoterm_place),
    incoterm_place_by_hand:
      order.incoterm_place !== null &&
      order.incoterm_place !== followingPlace(order.incoterm_code ?? "", names.delivery_location),
    goods_category: order.goods_category ?? "",
    high_value_category: order.high_value_category ?? "",
    requirements: Object.fromEntries(REQUIREMENTS.map((name) => [name, order[name]])) as Record<Requirement, boolean>,
    mega: order.min_internal_height_m !== null,
    min_internal_height_m: text(order.min_internal_height_m),
    declared_amount: text(order.declared_value?.amount),
    declared_currency: text(order.declared_value?.currency),
    note_internal: text(order.note_internal),
    note_carrier: text(order.note_carrier),
    note_freight_exchange: text(order.note_freight_exchange),
    pickup_instruction: text(order.pickup_instruction),
    pickup_instruction_visibility: order.pickup_instruction_visibility,
    delivery_instruction: text(order.delivery_instruction),
    delivery_instruction_visibility: order.delivery_instruction_visibility,
    lines: order.lines.map((line) => ({
      key: newKey(),
      id: line.id,
      description: text(line.description),
      package_type: text(line.package_type),
      quantity: num(line.quantity),
      inner_quantity: num(line.inner_quantity),
      inner_package_type: text(line.inner_package_type),
      pallet_type: line.pallet_type ?? "",
      length_cm: num(line.length_cm),
      width_cm: num(line.width_cm),
      height_cm: num(line.height_cm),
      weight_kg: num(line.weight_kg),
      volume_m3: num(line.volume_m3),
      declared_ldm: num(line.declared_ldm),
      declared_pallet_places: num(line.declared_pallet_places),
      stackable: line.stackable,
      marks: text(line.marks),
      odour_emitting: line.odour_emitting,
      odour_sensitive: line.odour_sensitive,
    })),
    dangerous_goods: order.dangerous_goods.map((dg) => ({
      key: newKey(),
      id: dg.id,
      line_index: num(dg.line_index),
      un_number: text(dg.un_number),
      proper_shipping_name: text(dg.proper_shipping_name),
      hazard_class: text(dg.hazard_class),
      subsidiary_hazards: dg.subsidiary_hazards.join(", "),
      packing_group: text(dg.packing_group),
      package_count: num(dg.package_count),
      package_type: text(dg.package_type),
      quantity: num(dg.quantity),
      quantity_unit: text(dg.quantity_unit),
      transport_category: num(dg.transport_category),
      tunnel_code: text(dg.tunnel_code),
      environmentally_hazardous: dg.environmentally_hazardous,
      limited_quantity: dg.limited_quantity,
      excepted_quantity: dg.excepted_quantity,
    })),
    temperature: order.temperature
      ? {
          temp_setpoint_c: num(order.temperature.temp_setpoint_c),
          temp_min_c: num(order.temperature.temp_min_c),
          temp_max_c: num(order.temperature.temp_max_c),
          temp_tolerance_min: num(order.temperature.temp_tolerance_min),
          precool_required: order.temperature.precool_required,
          gdp: order.temperature.gdp,
        }
      : null,
  };
}

/** The result of reading the form: the body to send, or the fields whose input is not readable. */
export interface FormReading {
  input: OrderInput | null;
  /** Paths (as the server's findings name them) whose text is not a number or is incomplete. */
  invalid: string[];
}

/** A new line with nothing filled in: the form starts with one, so it is not sent (D130). */
export function isBlankLine(line: LineDraft): boolean {
  return (
    line.id === null &&
    !line.stackable &&
    !line.odour_emitting &&
    !line.odour_sensitive &&
    line.pallet_type === "" &&
    [
      line.description,
      line.package_type,
      line.quantity,
      line.inner_quantity,
      line.inner_package_type,
      line.length_cm,
      line.width_cm,
      line.height_cm,
      line.weight_kg,
      line.volume_m3,
      line.declared_ldm,
      line.declared_pallet_places,
      line.marks,
    ].every((v) => v.trim() === "")
  );
}

/**
 * The lines to send: blank new lines at the end are left out, unless an ADR line points to one,
 * so the earlier lines keep their indexes and the server's finding paths still match the form.
 */
function sentLineCount(form: OrderForm): number {
  const pointed = new Set(form.dangerous_goods.map((dg) => dg.line_index).filter((v) => v !== ""));
  let count = form.lines.length;
  while (count > 0) {
    const last = form.lines[count - 1];
    if (!last || !isBlankLine(last) || pointed.has(String(count - 1))) break;
    count -= 1;
  }
  return count;
}

const INTEGER = /^-?\d+$/;
const DECIMAL = /^-?\d+(\.\d+)?$/;

/**
 * Reads the form into `OrderIn`. Only the input's form is checked here (a number field must hold a
 * number); whether the order is complete or consistent is the server's to say (D130).
 */
export function readForm(form: OrderForm): FormReading {
  const invalid: string[] = [];
  const str = (value: string): string | null => (value === "" ? null : value);
  const int = (value: string, path: string): number | null => {
    const v = value.trim();
    if (v === "") return null;
    if (!INTEGER.test(v)) {
      invalid.push(path);
      return null;
    }
    return Number(v);
  };
  // Decimals stay strings: the API reads them as Decimal, so nothing is lost to a float.
  const dec = (value: string, path: string): string | null => {
    const v = value.trim().replace(/\s/g, "").replace(",", ".");
    if (v === "") return null;
    if (!DECIMAL.test(v)) {
      invalid.push(path);
      return null;
    }
    return v;
  };
  const window = (typed: WindowDraft, path: string) => {
    // Enter in a time field sends the form before the field has read its text.
    const value = withTimesRead(typed);
    const time = (name: "earliest_time" | "latest_time"): string | null => {
      const v = value[name].trim();
      if (v !== "" && parseClock(v) === null) invalid.push(`${path}.${name}`);
      return str(v);
    };
    return {
      earliest_date: str(value.earliest_date),
      earliest_time: time("earliest_time"),
      latest_date: str(value.latest_date),
      latest_time: time("latest_time"),
    };
  };

  if (!form.customer) invalid.push("customer_id");
  const amount = dec(form.declared_amount, "declared_value");
  const minHeight = form.mega ? dec(form.min_internal_height_m, "min_internal_height_m") : null;
  const currency = form.declared_currency.trim().toUpperCase();
  let declared: OrderInput["declared_value"] = null;
  if (amount !== null && currency !== "") declared = { amount, currency };
  else if ((amount !== null || currency !== "") && !invalid.includes("declared_value")) invalid.push("declared_value");

  const pickup = window(form.pickup, "pickup");
  const delivery = window(form.delivery, "delivery");

  const lines = form.lines.slice(0, sentLineCount(form)).map((line, i) => {
    const base = `lines[${String(i)}]`;
    return {
      id: line.id,
      description: str(line.description),
      package_type: str(line.package_type),
      quantity: int(line.quantity, `${base}.quantity`),
      inner_quantity: int(line.inner_quantity, `${base}.inner_quantity`),
      inner_package_type: str(line.inner_package_type),
      pallet_type: line.pallet_type === "" ? null : line.pallet_type,
      length_cm: int(line.length_cm, `${base}.length_cm`),
      width_cm: int(line.width_cm, `${base}.width_cm`),
      height_cm: int(line.height_cm, `${base}.height_cm`),
      weight_kg: dec(line.weight_kg, `${base}.weight_kg`),
      volume_m3: dec(line.volume_m3, `${base}.volume_m3`),
      declared_ldm: dec(line.declared_ldm, `${base}.declared_ldm`),
      declared_pallet_places: int(line.declared_pallet_places, `${base}.declared_pallet_places`),
      stackable: line.stackable,
      marks: str(line.marks),
      odour_emitting: line.odour_emitting,
      odour_sensitive: line.odour_sensitive,
    };
  });

  const dangerousGoods = form.dangerous_goods.map((dg, i) => {
    const base = `dangerous_goods[${String(i)}]`;
    return {
      id: dg.id,
      line_index: dg.line_index === "" ? null : Number(dg.line_index),
      un_number: str(dg.un_number.trim()),
      proper_shipping_name: str(dg.proper_shipping_name),
      hazard_class: str(dg.hazard_class.trim()),
      subsidiary_hazards: dg.subsidiary_hazards
        .split(",")
        .map((x) => x.trim())
        .filter(Boolean),
      packing_group: str(dg.packing_group),
      package_count: int(dg.package_count, `${base}.package_count`),
      package_type: str(dg.package_type),
      quantity: dec(dg.quantity, `${base}.quantity`),
      quantity_unit: str(dg.quantity_unit.trim()),
      transport_category: int(dg.transport_category, `${base}.transport_category`),
      tunnel_code: str(dg.tunnel_code.trim()),
      environmentally_hazardous: dg.environmentally_hazardous,
      limited_quantity: dg.limited_quantity,
      excepted_quantity: dg.excepted_quantity,
    };
  });

  const temperature = form.temperature
    ? {
        temp_setpoint_c: dec(form.temperature.temp_setpoint_c, "temperature.temp_setpoint_c"),
        temp_min_c: dec(form.temperature.temp_min_c, "temperature.temp_min_c"),
        temp_max_c: dec(form.temperature.temp_max_c, "temperature.temp_max_c"),
        temp_tolerance_min: int(form.temperature.temp_tolerance_min, "temperature.temp_tolerance_min"),
        precool_required: form.temperature.precool_required,
        gdp: form.temperature.gdp,
      }
    : null;

  if (invalid.length > 0 || !form.customer) return { input: null, invalid };
  return {
    invalid,
    input: {
      order_type: form.order_type,
      load_type: form.load_type === "" ? null : form.load_type,
      customer_id: form.customer.id,
      contact_id: form.contact?.id ?? null,
      // A suggested payer is the server's to keep or suggest again (D140); a manual one is kept.
      payer_customer_id: form.payer?.id ?? null,
      payer_source: form.payer_source,
      department_id: form.department?.id ?? null,
      department_source: form.department_source,
      shipper_customer_id: form.shipper?.id ?? null,
      consignee_customer_id: form.consignee?.id ?? null,
      pickup_location_id: form.pickup_location?.id ?? null,
      delivery_location_id: form.delivery_location?.id ?? null,
      pickup,
      delivery,
      delivery_time_type: form.delivery_time_type === "" ? null : form.delivery_time_type,
      customer_reference: str(form.customer_reference),
      po_number: str(form.po_number),
      pickup_reference: str(form.pickup_reference),
      delivery_reference: str(form.delivery_reference),
      incoterm_code: form.incoterm_code === "" ? null : form.incoterm_code,
      incoterm_place: form.incoterm_code === "" ? null : str(form.incoterm_place),
      incoterm_version: INCOTERM_VERSION,
      goods_category: form.goods_category === "" ? null : form.goods_category,
      high_value_category: form.high_value_category === "" ? null : form.high_value_category,
      ...form.requirements,
      min_internal_height_m: minHeight,
      declared_value: declared,
      note_internal: str(form.note_internal),
      note_carrier: str(form.note_carrier),
      note_freight_exchange: str(form.note_freight_exchange),
      pickup_instruction: str(form.pickup_instruction),
      pickup_instruction_visibility: form.pickup_instruction_visibility,
      delivery_instruction: str(form.delivery_instruction),
      delivery_instruction_visibility: form.delivery_instruction_visibility,
      lines,
      dangerous_goods: dangerousGoods,
      temperature,
    },
  };
}

/**
 * May this field change (D138)? `editable` is `actions.editable_fields`: null = every field.
 * A line field is `lines.<name>`; adding or removing lines is `lines`, the ADR lines
 * `dangerous_goods` and the temperature requirement `temperature`, none of which a delivered order
 * allows.
 */
export function isEditable(editable: readonly string[] | null | undefined, field: string): boolean {
  if (editable === null || editable === undefined) return true;
  return editable.includes(field);
}

/**
 * The form field a finding's path points to: `declared_value_cents` → `declared_value`, and a
 * window's missing bound (`pickup.earliest`) → its date input (`pickup.earliest_date`).
 */
export function fieldOfPath(path: string): string {
  // The amount input; the currency has its own (`declared_value_currency`).
  if (path === "declared_value_cents") return "declared_value";
  if (/^(pickup|delivery)\.(earliest|latest)$/.test(path)) return `${path}_date`;
  return path;
}

/** Findings for exactly this field path. */
export function findingsAt(findings: readonly Finding[], path: string): Finding[] {
  return findings.filter((f) => f.path !== null && fieldOfPath(f.path) === path);
}

/** Findings for a row or group and everything inside it, e.g. `lines[0]` with `lines[0].weight_kg`. */
export function findingsUnder(findings: readonly Finding[], prefix: string): Finding[] {
  return findings.filter(
    (f) => f.path !== null && (f.path === prefix || f.path.startsWith(`${prefix}.`) || f.path.startsWith(`${prefix}[`)),
  );
}

/** Element id of a form field, so a finding can link to it. */
export function fieldElementId(path: string): string {
  return `order-field-${fieldOfPath(path).replace(/[^a-zA-Z0-9_-]/g, "-")}`;
}

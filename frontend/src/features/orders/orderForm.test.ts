import { describe, expect, it } from "vitest";

import { CUSTOMER_ID, detail, MILL_ID, WAREHOUSE_ID } from "./fixtures";
import { INCOTERMS, emptyDangerousGood, emptyForm, emptyLine, fieldElementId, isMegaHeight, findingsAt, findingsUnder, formFromDetail, formFreightTerms, formSnapshot, freightTermsFor, isEditable, readForm, withDeliveryPlace, withIncoterm, withWindowValue } from "./orderForm";
import { problemOf } from "./problems";

describe("order form conversions", () => {
  it("reads a saved order back unchanged: ids, decimal strings and local clock times", () => {
    const order = detail({
      dangerous_goods: [
        {
          id: "00000000-0000-4000-8000-0000000000f1",
          line_index: 0,
          un_number: "1263",
          proper_shipping_name: "PAINT",
          hazard_class: "3",
          subsidiary_hazards: ["6.1", "8"],
          packing_group: "III",
          package_count: 2,
          package_type: "drum",
          quantity: "40.000",
          quantity_unit: "L",
          transport_category: 3,
          tunnel_code: "(D/E)",
          environmentally_hazardous: false,
          limited_quantity: false,
          excepted_quantity: false,
        },
      ],
      temperature: { temp_setpoint_c: "4.0", temp_min_c: "2.0", temp_max_c: "8.0", temp_tolerance_min: 30, precool_required: true, gdp: false },
    });
    const { input, invalid } = readForm(formFromDetail(order));
    expect(invalid).toEqual([]);
    expect(input).toMatchObject({
      customer_id: CUSTOMER_ID,
      payer_customer_id: CUSTOMER_ID,
      payer_source: "incoterm",
      incoterm_code: "DAP",
      incoterm_place: "Hamburg",
      incoterm_version: "2020",
      pickup_location_id: MILL_ID,
      delivery_location_id: WAREHOUSE_ID,
      pickup: { earliest_date: "2026-12-15", earliest_time: "06:00", latest_date: "2026-12-15", latest_time: "12:00" },
      declared_value: { amount: "1250.00", currency: "EUR" },
      delivery_tail_lift: true,
      pickup_instruction_visibility: "print",
      temperature: { temp_setpoint_c: "4.0", temp_min_c: "2.0", temp_max_c: "8.0", temp_tolerance_min: 30, precool_required: true, gdp: false },
    });
    // Decimals stay the API's strings (rule 3: no float); the line keeps its id.
    expect(input?.lines[0]).toMatchObject({ id: order.lines[0]?.id, quantity: 20, weight_kg: "5000.00", pallet_type: "EUR" });
    expect(input?.dangerous_goods[0]).toMatchObject({
      id: "00000000-0000-4000-8000-0000000000f1",
      line_index: 0,
      subsidiary_hazards: ["6.1", "8"],
      quantity: "40.000",
      transport_category: 3,
    });
  });

  it("leaves out the blank new lines at the end, so an empty line never counts as a goods line (D130)", () => {
    const customer = { id: CUSTOMER_ID, name: "Demo Paper Oy", archived: false, po_required: false, customer_reference_required: false, own_company: false };
    const filled = { ...emptyLine(), quantity: "20", pallet_type: "EUR" as const };
    const base = { ...emptyForm(), customer, payer: customer };
    expect(readForm(base).input?.lines).toEqual([]);
    expect(readForm({ ...base, lines: [filled, emptyLine(), emptyLine()] }).input?.lines).toHaveLength(1);
    // A blank line between filled ones keeps its place, so the indexes still match the form.
    expect(readForm({ ...base, lines: [emptyLine(), filled] }).input?.lines).toHaveLength(2);
    // A blank line that an ADR line points to is sent, and so is a saved one (it has an id).
    const pointed = { ...base, lines: [filled, emptyLine()], dangerous_goods: [{ ...emptyDangerousGood(), line_index: "1" }] };
    expect(readForm(pointed).input?.lines).toHaveLength(2);
    expect(readForm({ ...base, lines: [{ ...emptyLine(), id: "00000000-0000-4000-8000-0000000000aa" }] }).input?.lines).toHaveLength(1);
  });

  it("Mega is form state only: the height is sent while it is ticked (D139)", () => {
    const customer = { id: CUSTOMER_ID, name: "Demo Paper Oy", archived: false, po_required: false, customer_reference_required: false, own_company: false };
    const base = { ...emptyForm(), customer, payer: customer, min_internal_height_m: "3.00" };
    expect(readForm({ ...base, mega: true }).input?.min_internal_height_m).toBe("3.00");
    expect(readForm({ ...base, mega: false }).input?.min_internal_height_m).toBeNull();
    expect(readForm({ ...base, mega: true }).input).not.toHaveProperty("mega");
    expect(formFromDetail(detail({ min_internal_height_m: "3.20" })).mega).toBe(true);
    expect(formFromDetail(detail()).mega).toBe(false);
    expect(["3", "3.0", "3.00"].every(isMegaHeight)).toBe(true);
    expect(["3.20", "2.95", "30"].some(isMegaHeight)).toBe(false);
  });

  it("an unchanged delivered order is sent back as it was saved, so no field counts as changed (D138)", () => {
    const order = detail({
      status: "delivered",
      po_number: "DEMO-PO-1",
      note_internal: "  keep spaces  ",
      incoterm_code: "DAP",
      incoterm_place: "Hamburg",
      temperature: { temp_setpoint_c: "4.0", temp_min_c: null, temp_max_c: null, temp_tolerance_min: null, precool_required: false, gdp: true },
    });
    const { input } = readForm(formFromDetail(order));
    if (!input) throw new Error("the form reads");
    const sent = input as unknown as Record<string, unknown>;
    const saved = order as unknown as Record<string, unknown>;
    const ignored = new Set(["pickup", "delivery", "lines", "dangerous_goods", "temperature", "declared_value"]);
    for (const [name, value] of Object.entries(sent)) {
      if (!ignored.has(name)) expect([name, value]).toEqual([name, saved[name]]);
    }
    expect(input.declared_value).toEqual(order.declared_value);
    expect(input.temperature).toEqual(order.temperature);
    // Clock times lose only the seconds the API adds back (06:00 = 06:00:00).
    expect(input.pickup).toEqual({ earliest_date: "2026-12-15", earliest_time: "06:00", latest_date: "2026-12-15", latest_time: "12:00" });
    const [line] = order.lines;
    if (!line) throw new Error("fixture has a line");
    // Every input field of the line as stored (the computed ones are not sent).
    const sentLine = input.lines[0] ?? {};
    for (const [name, value] of Object.entries(sentLine)) expect([name, value]).toEqual([name, (line as Record<string, unknown>)[name]]);
    expect(Object.keys(sentLine)).toHaveLength(18);
  });

  it("names the inputs that are not numbers and sends nothing then", () => {
    const form = formFromDetail(detail());
    const [line] = form.lines;
    if (!line) throw new Error("fixture has a line");
    form.lines[0] = { ...line, quantity: "20 pcs", weight_kg: "5,5" };
    form.declared_amount = "";
    form.declared_currency = "EUR";
    const reading = readForm(form);
    expect(reading.input).toBeNull();
    expect(reading.invalid).toEqual(["declared_value", "lines[0].quantity"]);
    form.lines[0] = { ...form.lines[0], quantity: "20" };
    form.declared_currency = "";
    // A decimal comma is read as a point; the value stays a string.
    expect(readForm(form).input?.lines[0]?.weight_kg).toBe("5.5");
  });

  it("needs the orderer before anything is sent", () => {
    expect(readForm(emptyForm())).toEqual({ input: null, invalid: ["customer_id"] });
  });

  it("locks the fields a delivered order does not allow (D138)", () => {
    const delivered = ["customer_reference", "lines.weight_kg", "lines.declared_ldm", "payer_customer_id"];
    expect(isEditable(null, "load_type")).toBe(true);
    expect(isEditable(delivered, "customer_reference")).toBe(true);
    expect(isEditable(delivered, "lines.weight_kg")).toBe(true);
    expect(isEditable(delivered, "lines.quantity")).toBe(false);
    expect(isEditable(delivered, "lines")).toBe(false);
    expect(isEditable(delivered, "dangerous_goods")).toBe(false);
    expect(isEditable([], "note_internal")).toBe(false);
  });

  it("finds the findings of a field and of a row", () => {
    const findings = [
      { code: "missing_po_number", severity: "blocking", path: "po_number", detail: null },
      { code: "line_value_not_positive", severity: "blocking", path: "lines[0].weight_kg", detail: null },
      { code: "dg_limited_and_excepted", severity: "blocking", path: "lines[10]", detail: null },
      { code: "declared_value_negative", severity: "blocking", path: "declared_value_cents", detail: null },
    ] as const;
    expect(findingsAt(findings, "po_number").map((f) => f.code)).toEqual(["missing_po_number"]);
    expect(findingsAt(findings, "declared_value").map((f) => f.code)).toEqual(["declared_value_negative"]);
    expect(findingsUnder(findings, "lines[0]").map((f) => f.code)).toEqual(["line_value_not_positive"]);
    expect(fieldElementId("lines[0].weight_kg")).toBe("order-field-lines-0--weight_kg");
    // A missing window bound points to its date input.
    const missing = [{ code: "missing_pickup_earliest", severity: "blocking", path: "pickup.earliest", detail: null }] as const;
    expect(findingsAt(missing, "pickup.earliest_date").map((f) => f.code)).toEqual(["missing_pickup_earliest"]);
    expect(fieldElementId("pickup.earliest")).toBe("order-field-pickup-earliest_date");
  });
});

describe("refusals", () => {
  it("reads the API's 409 and 422 bodies", () => {
    expect(problemOf(409, { detail: "stale" })).toEqual({ kind: "stale" });
    expect(problemOf(409, { detail: { code: "not_editable", fields: ["load_type"], allowed_fields: ["po_number"] } })).toEqual({
      kind: "not_editable",
      fields: ["load_type"],
      allowed: ["po_number"],
    });
    expect(problemOf(409, { detail: { code: "deletion_blocked", blocks: ["holds"] } })).toEqual({ kind: "deletion_blocked", blocks: ["holds"] });
    expect(problemOf(409, { detail: { code: "forbidden_transition", current: "cancelled", target: "open" } })).toEqual({
      kind: "forbidden_transition",
      current: "cancelled",
      target: "open",
    });
    expect(problemOf(422, { detail: "reason_required" })).toEqual({ kind: "reason_required" });
    expect(problemOf(422, { detail: { code: "location_invalid", field: "pickup_location_id" } })).toEqual({
      kind: "reference",
      code: "location_invalid",
      field: "pickup_location_id",
    });
    const finding = { code: "missing_po_number", severity: "blocking", path: "po_number", detail: null };
    expect(problemOf(422, { detail: { code: "validation_failed", findings: [finding, "junk"] } })).toEqual({
      kind: "validation_failed",
      findings: [finding],
    });
    expect(problemOf(422, { detail: [{ loc: ["body", "lines", 0, "weight_kg"], msg: "x" }] })).toEqual({
      kind: "invalid_input",
      fields: ["lines[0].weight_kg"],
    });
    expect(problemOf(403, null)).toEqual({ kind: "forbidden" });
    expect(problemOf(500, "oops")).toEqual({ kind: "failed" });
  });

  describe("freight terms before the save follow the payer (D140, 21.12.2026)", () => {
    const party = (id: string) => ({ id, name: id, archived: false, po_required: false, customer_reference_required: false, own_company: false });
    const base = { ...emptyForm(), customer: party("orderer"), shipper: party("shipper"), consignee: party("consignee") };

    it("follow the payer: shipper prepaid, consignee collect, anyone else third party", () => {
      expect(freightTermsFor("s", "s", "c")).toBe("prepaid");
      expect(freightTermsFor("c", "s", "c")).toBe("collect");
      expect(freightTermsFor("x", "s", "c")).toBe("third_party");
      expect(freightTermsFor(null, "s", "c")).toBeNull();
      // PR #69's open points: with a party missing, a payer that is not the other gives none
      expect(freightTermsFor("s", "s", null)).toBe("prepaid");
      expect(freightTermsFor("c", null, "c")).toBe("collect");
      expect(freightTermsFor("x", "s", null)).toBeNull();
      expect(freightTermsFor("x", null, null)).toBeNull();
    });

    it("a suggested payer follows the Incoterm's side, else the orderer", () => {
      expect(formFreightTerms({ ...base, incoterm_code: "DAP" })).toBe("prepaid");
      expect(formFreightTerms({ ...base, incoterm_code: "FCA" })).toBe("collect");
      expect(formFreightTerms({ ...base, incoterm_code: "FOB" })).toBeNull(); // the server tells (D142)
      expect(formFreightTerms({ ...base, customer: party("shipper") })).toBe("prepaid");
      expect(formFreightTerms({ ...base, incoterm_code: "DAP", shipper: null })).toBeNull();
      // freight terms belong to a goods carriage for an outside customer only, as the server
      // stores them (backend test_an_order_without_goods_or_an_internal_one_has_no_freight_terms)
      expect(formFreightTerms({ ...base, order_type: "washing" })).toBeNull();
      // a manual source without a payer takes the suggestion, as the server does
      expect(formFreightTerms({ ...base, incoterm_code: "FCA", payer: null, payer_source: "manual" })).toBe("collect");
      const own = { ...party("own"), own_company: true };
      expect(formFreightTerms({ ...base, customer: own, incoterm_code: "DAP" })).toBeNull();
      expect(formFreightTerms({ ...base, customer: own, payer: own, payer_source: "manual" })).toBeNull();
    });

    it("a manual payer decides whatever the Incoterm", () => {
      expect(formFreightTerms({ ...base, incoterm_code: "FCA", payer: party("shipper"), payer_source: "manual" })).toBe("prepaid");
      expect(formFreightTerms({ ...base, incoterm_code: "DAP", payer: party("agent"), payer_source: "manual" })).toBeNull();
      // ^ it may be a party's paying company (D142): the server says after the save
    });
  });
});

describe("values that follow another until changed by hand (D149)", () => {
  const place = (city: string | null) => ({
    id: "p1",
    name: "Demo Site",
    archived: false,
    city,
    country: "FI",
    timezone: "Europe/Helsinki",
    booking_required: false,
    requires_pickup_reference: false,
    requires_delivery_reference: false,
  });

  it("the latest date follows the earliest one", () => {
    const first = withWindowValue(emptyForm().pickup, "earliest_date", "2026-12-28");
    expect(first.latest_date).toBe("2026-12-28");
    const moved = withWindowValue(first, "earliest_date", "2026-12-29");
    expect(moved.latest_date).toBe("2026-12-29");
    const byHand = withWindowValue(moved, "latest_date", "2026-12-30");
    expect(withWindowValue(byHand, "earliest_date", "2026-12-28").latest_date).toBe("2026-12-30");
  });

  it("a draft's window of one day moves as one; a longer one and a confirmed order keep the end", () => {
    const window = (latest_date: string, status: "draft" | "open" = "draft") =>
      formFromDetail(detail({ status, pickup: { ...detail().pickup, earliest_date: "2026-12-28", latest_date } })).pickup;
    expect(withWindowValue(window("2026-12-28"), "earliest_date", "2026-12-29").latest_date).toBe("2026-12-29");
    expect(withWindowValue(window("2026-12-30"), "earliest_date", "2026-12-29").latest_date).toBe("2026-12-30");
    expect(withWindowValue(window("2026-12-28", "open"), "earliest_date", "2026-12-29").latest_date).toBe("2026-12-28");
  });

  it("a mark alone is no unsaved change", () => {
    const form = emptyForm();
    expect(formSnapshot({ ...form, incoterm_place_by_hand: true })).toBe(formSnapshot(form));
    expect(formSnapshot({ ...form, po_number: "1" })).not.toBe(formSnapshot(form));
  });

  it("the place of a delivered term follows the delivery city", () => {
    let form = withDeliveryPlace(withIncoterm(emptyForm(), "DAP"), place("Turku"));
    expect(form.incoterm_place).toBe("Turku");
    form = withDeliveryPlace(form, place("Oulu"));
    expect(form.incoterm_place).toBe("Oulu");
    expect(withIncoterm(form, "DDP").incoterm_place).toBe("Oulu");
    // another term's place is not the delivery city
    expect(withIncoterm(form, "FCA").incoterm_place).toBe("");
    expect(withDeliveryPlace(withIncoterm(form, "FCA"), place("Turku")).incoterm_place).toBe("");
    const byHand = { ...form, incoterm_place: "Demo Terminal", incoterm_place_by_hand: true };
    expect(withDeliveryPlace(byHand, place("Turku")).incoterm_place).toBe("Demo Terminal");
    expect(withIncoterm(byHand, "DPU").incoterm_place).toBe("Demo Terminal");
    // the other end of the transport: a place given by hand would be wrong
    const origin = { ...withIncoterm(form, "EXW"), incoterm_place: "Tampere", incoterm_place_by_hand: true };
    expect(withIncoterm(origin, "FCA").incoterm_place).toBe("Tampere");
    expect(withIncoterm(origin, "DAP")).toMatchObject({ incoterm_place: "Oulu", incoterm_place_by_hand: false });
    expect(withIncoterm(byHand, "")).toMatchObject({ incoterm_place: "", incoterm_place_by_hand: false });
  });

  it("the sea terms are last in the menu", () => {
    expect(INCOTERMS.slice(-4)).toEqual(["FAS", "FOB", "CFR", "CIF"]);
  });
});

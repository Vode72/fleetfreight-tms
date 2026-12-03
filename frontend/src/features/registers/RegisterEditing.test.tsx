import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { components } from "../../api/schema";
import type { AuthUser } from "../../auth/roles";
import en from "../../i18n/en.json";
import fi from "../../i18n/fi.json";
import { setLanguage } from "../../i18n";
import { PHONE_QUERY, TABLET_QUERY } from "../../layout/useMediaQuery";
import { empty, json, mockBackend, USERS, type MockBackend, type RecordedCall } from "../../test/mockBackend";
import { renderApp } from "../../test/renderApp";
import { saveFailure } from "./editing";
import { validateTerminal } from "./TerminalForm";
import { validateTruck } from "./TruckForm";

type TruckItem = components["schemas"]["TruckItem"];
type TruckDetail = components["schemas"]["TruckDetail"];
type TerminalItem = components["schemas"]["TerminalItem"];
type TerminalDetail = components["schemas"]["TerminalDetail"];
type LoadUnitItem = components["schemas"]["LoadUnitItem"];

const CARRIER = "00000000-0000-4000-8000-0000000000c1";
const HOME = "00000000-0000-4000-8000-0000000000d1";
const TRUCK_ID = "00000000-0000-4000-8000-000000000001";
const TERMINAL_ID = "00000000-0000-4000-8000-0000000000e1";
const UNIT_ID = "00000000-0000-4000-8000-0000000000b1";

const TRUCK: TruckItem = {
  id: TRUCK_ID,
  registration: "DEMO-001",
  type: "tractor",
  carrier_id: CARRIER,
  carrier_name: "Demo Kuljetus Oy",
  length_m: "6.20",
  max_gross_weight_kg: 26000,
  max_combination_weight_kg: null,
  axles: 3,
  low_fifth_wheel: false,
  drawbar_hitch: false,
  home_location_name: null,
  archived_at: null,
};

const TRUCK_DETAIL: TruckDetail = {
  ...TRUCK,
  kerb_weight_kg: 7800,
  fifth_wheel_from_front_m: null,
  home_location_id: null,
  fixed_body_registration: null,
};

const TERMINAL: TerminalItem = {
  id: TERMINAL_ID,
  name: "Demo Terminal Kuopio",
  postal_code: "70100",
  city: "Kuopio",
  country: "FI",
  loading_docks: 6,
  cold_storage: false,
  temperature_min: null,
  temperature_max: null,
  reefer_plug_count: null,
  has_coordinates: false,
  archived_at: null,
};

const TERMINAL_DETAIL: TerminalDetail = {
  ...TERMINAL,
  address: null,
  timezone: "Europe/Helsinki",
  latitude: null,
  longitude: null,
  booking_required: false,
  max_vehicle_length_m: null,
  side_loading_possible: false,
  forklift_available: true,
  mobile_ramp_available: null,
};

const UNIT: LoadUnitItem = {
  id: UNIT_ID,
  registration: "DEMO-TRL-1",
  type: "trailer",
  body_type: "reefer",
  carrier_id: CARRIER,
  carrier_name: "Demo Kuljetus Oy",
  truck_registration: null,
  internal_length_m: "13.40",
  ldm: "13.6",
  pallet_places: 33,
  max_gross_weight_kg: 39000,
  tail_lift: false,
  side_doors: false,
  ownership: "own",
  archived_at: null,
};

function page(items: unknown[], call: RecordedCall) {
  const query = new URL(call.path, "http://x").searchParams;
  return json({ items, total: items.length, limit: Number(query.get("limit")), offset: Number(query.get("offset")) });
}

function backendWithRegisters(user: AuthUser = USERS.planner): MockBackend {
  const backend = mockBackend({ user });
  backend.routes["GET /trucks"] = (call) => page([TRUCK], call);
  backend.routes["GET /load-units"] = (call) => page([UNIT], call);
  backend.routes["GET /terminals"] = (call) => page([TERMINAL], call);
  backend.routes["GET /register-options"] = () =>
    json({ carriers: [{ id: CARRIER, name: "Demo Kuljetus Oy" }], home_locations: [{ id: HOME, name: "Demo Depot" }] });
  backend.routes[`GET /trucks/${TRUCK_ID}`] = () => json(TRUCK_DETAIL);
  backend.routes[`GET /terminals/${TERMINAL_ID}`] = () => json(TERMINAL_DETAIL);
  return backend;
}

function listGets(backend: MockBackend, path: string): number {
  return backend.calls.filter((c) => c.method === "GET" && c.path.startsWith(`${path}?`)).length;
}

function setPhone() {
  const matching = new Set([PHONE_QUERY, TABLET_QUERY]);
  vi.stubGlobal("matchMedia", (q: string) => ({
    matches: matching.has(q),
    media: q,
    onchange: null,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    addListener: () => undefined,
    removeListener: () => undefined,
    dispatchEvent: () => false,
  }));
}

async function fill(label: string, value: string) {
  const input = screen.getByLabelText(new RegExp(`^${label.replace(/[()]/g, "\\$&")}`));
  await userEvent.clear(input);
  await userEvent.type(input, value);
}

describe("register editing", () => {
  it("hides every editing control from viewers", async () => {
    const backend = backendWithRegisters(USERS.viewer);
    await renderApp("/registers", { backend });

    await screen.findByRole("table", { name: en.registers.tabs.trucks });
    expect(screen.queryByRole("button", { name: en.registers.form.addTruck })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Archive/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Edit/ })).not.toBeInTheDocument();
  });

  it("adds a truck and reloads the list", async () => {
    const backend = backendWithRegisters();
    backend.routes["POST /trucks"] = () => json(TRUCK_DETAIL, 201);
    await renderApp("/registers", { backend });
    await screen.findByRole("table", { name: en.registers.tabs.trucks });

    await userEvent.click(screen.getByRole("button", { name: en.registers.form.addTruck }));
    const dialog = await screen.findByRole("dialog", { name: en.registers.form.addTruck });
    await within(dialog).findByLabelText(/^Registration/);

    await fill(en.registers.columns.registration, "demo-9");
    await userEvent.selectOptions(screen.getByLabelText(/^Carrier/), CARRIER);
    await userEvent.selectOptions(screen.getByLabelText(/^Home base/), HOME);
    await fill(en.registers.columns.length, "6,20");
    await fill(en.registers.form.kerbWeight, "7800");
    await fill(en.registers.columns.maxGross, "26000");
    await fill(en.registers.columns.axles, "3");
    await userEvent.click(screen.getByLabelText(en.registers.features.lowFifthWheel));
    const before = listGets(backend, "/trucks");
    await userEvent.click(within(dialog).getByRole("button", { name: en.registers.form.save }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    const [post] = backend.callsTo("POST", "/trucks");
    if (!post) throw new Error("expected a POST");
    expect(post.headers.get("X-Requested-With")).toBe("fleetfreight");
    expect(JSON.parse(post.body)).toEqual({
      registration: "demo-9",
      type: "tractor",
      carrier_id: CARRIER,
      length_m: "6.20", // the comma becomes a decimal point; sent as a string, not a float
      kerb_weight_kg: 7800,
      max_gross_weight_kg: 26000,
      axles: 3,
      fifth_wheel_from_front_m: null,
      low_fifth_wheel: true,
      drawbar_hitch: false,
      max_combination_weight_kg: null,
      home_location_id: HOME,
    });
    await waitFor(() => {
      expect(listGets(backend, "/trucks")).toBe(before + 1);
    });
  });

  it("shows field errors before sending and does not send a broken truck", async () => {
    const backend = backendWithRegisters();
    await renderApp("/registers", { backend });
    await userEvent.click(await screen.findByRole("button", { name: en.registers.form.addTruck }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByLabelText(/^Registration/);

    await fill(en.registers.form.kerbWeight, "8000");
    await fill(en.registers.columns.maxGross, "7000");
    await userEvent.click(within(dialog).getByRole("button", { name: en.registers.form.save }));

    expect(within(dialog).getByRole("alert")).toHaveTextContent(en.registers.errors.checkFields);
    expect(screen.getByLabelText(/^Registration/)).toHaveAttribute("aria-invalid", "true");
    expect(dialog).toHaveTextContent(en.registers.errors.grossBelowKerb);
    expect(backend.callsTo("POST", "/trucks")).toHaveLength(0);
  });

  it("edits a truck and shows a taken registration at the field", async () => {
    const backend = backendWithRegisters();
    backend.routes[`PATCH /trucks/${TRUCK_ID}`] = () => json({ detail: "registration_taken" }, 409);
    await renderApp("/registers", { backend });
    await screen.findByRole("table");

    await userEvent.click(screen.getByRole("button", { name: "Edit DEMO-001" }));
    const dialog = await screen.findByRole("dialog", { name: en.registers.form.editTruck });
    expect(await within(dialog).findByLabelText(/^Registration/)).toHaveValue("DEMO-001");
    // D104: both coupling options are offered for either type.
    expect(within(dialog).getByLabelText(en.registers.features.drawbarHitch)).toBeInTheDocument();

    await fill(en.registers.columns.registration, "DEMO-002");
    await userEvent.click(within(dialog).getByRole("button", { name: en.registers.form.save }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(en.registers.errors.registrationTaken);
    expect(screen.getByLabelText(/^Registration/)).toHaveAttribute("aria-invalid", "true");
    expect(JSON.parse(backend.callsTo("PATCH", `/trucks/${TRUCK_ID}`)[0]?.body ?? "{}")).toMatchObject({
      registration: "DEMO-002",
      kerb_weight_kg: 7800,
    });
  });

  it("asks before archiving and explains a refusal", async () => {
    const backend = backendWithRegisters();
    backend.routes[`POST /trucks/${TRUCK_ID}/archive`] = () => json({ detail: "fixed_body_active" }, 409);
    await renderApp("/registers", { backend });
    await screen.findByRole("table");

    await userEvent.click(screen.getByRole("button", { name: "Archive DEMO-001" }));
    const question = await screen.findByRole("alertdialog", { name: "Archive DEMO-001?" });
    expect(backend.callsTo("POST", `/trucks/${TRUCK_ID}/archive`)).toHaveLength(0);

    await userEvent.click(within(question).getByRole("button", { name: en.registers.archive.archive }));
    expect(await within(question).findByRole("alert")).toHaveTextContent(en.registers.errors.fixedBodyActive);

    await userEvent.click(within(question).getByRole("button", { name: en.registers.form.cancel }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("archives and restores load units without a form", async () => {
    const backend = backendWithRegisters();
    backend.routes[`POST /load-units/${UNIT_ID}/archive`] = () =>
      json({ id: UNIT_ID, archived_at: "2026-12-02T20:00:00Z" });
    await renderApp("/registers", { backend });
    await userEvent.click(await screen.findByRole("tab", { name: en.registers.tabs.loadUnits }));
    await screen.findByRole("table", { name: en.registers.tabs.loadUnits });

    expect(screen.queryByRole("button", { name: /^Edit/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Archive DEMO-TRL-1" }));
    const question = await screen.findByRole("alertdialog");
    await userEvent.click(within(question).getByRole("button", { name: en.registers.archive.archive }));

    await waitFor(() => {
      expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    });
    expect(backend.callsTo("POST", `/load-units/${UNIT_ID}/archive`)).toHaveLength(1);
  });

  it("lets only admins archive terminals", async () => {
    const backend = backendWithRegisters(USERS.planner);
    await renderApp("/registers", { backend });
    await userEvent.click(await screen.findByRole("tab", { name: en.registers.tabs.terminals }));
    await screen.findByRole("table", { name: en.registers.tabs.terminals });

    expect(screen.getByRole("button", { name: "Edit Demo Terminal Kuopio" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Archive Demo Terminal Kuopio" })).not.toBeInTheDocument();
  });

  it("shows Restore for archived rows", async () => {
    const backend = backendWithRegisters(USERS.admin);
    backend.routes["GET /terminals"] = (call) => page([{ ...TERMINAL, archived_at: "2026-12-01T10:00:00Z" }], call);
    await renderApp("/registers", { backend });
    await userEvent.click(await screen.findByRole("tab", { name: en.registers.tabs.terminals }));
    await screen.findByRole("table", { name: en.registers.tabs.terminals });

    expect(screen.getByRole("button", { name: "Restore Demo Terminal Kuopio" })).toBeInTheDocument();
    // Archived rows are restored before they are edited.
    expect(screen.queryByRole("button", { name: "Edit Demo Terminal Kuopio" })).not.toBeInTheDocument();
  });

  it("edits a terminal: temperatures only with cold storage", async () => {
    const backend = backendWithRegisters();
    backend.routes[`PATCH /terminals/${TERMINAL_ID}`] = () => json(TERMINAL_DETAIL);
    await renderApp("/registers", { backend });
    await userEvent.click(await screen.findByRole("tab", { name: en.registers.tabs.terminals }));
    await userEvent.click(await screen.findByRole("button", { name: "Edit Demo Terminal Kuopio" }));
    const dialog = await screen.findByRole("dialog", { name: en.registers.form.editTerminal });
    await within(dialog).findByLabelText(/^Name/);

    expect(within(dialog).queryByLabelText(en.registers.form.temperatureMin)).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByLabelText(en.registers.columns.coldStorage));
    await fill(en.registers.form.temperatureMin, "-25");
    await fill(en.registers.form.temperatureMax, "8,0");
    await userEvent.click(within(dialog).getByRole("button", { name: en.registers.form.save }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(JSON.parse(backend.callsTo("PATCH", `/terminals/${TERMINAL_ID}`)[0]?.body ?? "{}")).toMatchObject({
      // D106: a known forklift stays known, an unknown ramp is sent as null.
      forklift_available: true,
      mobile_ramp_available: null,
      cold_storage: true,
      temperature_min: "-25",
      temperature_max: "8.0",
      loading_docks: 6,
    });
  });

  it("closes the form with Escape", async () => {
    const backend = backendWithRegisters();
    await renderApp("/registers", { backend });
    await userEvent.click(await screen.findByRole("button", { name: en.registers.form.addTruck }));
    await screen.findByRole("dialog");

    await userEvent.keyboard("{Escape}");

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("offers the actions on phone cards (D81)", async () => {
    setPhone();
    const backend = backendWithRegisters();
    await renderApp("/registers", { backend });

    const cards = await screen.findByRole("list", { name: en.registers.tabs.trucks });
    const card = within(cards).getByRole("listitem");
    expect(within(card).getByRole("button", { name: "Edit DEMO-001" })).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "Archive DEMO-001" })).toBeInTheDocument();
  });

  it("is translated to Finnish", async () => {
    await setLanguage("fi");
    const backend = backendWithRegisters();
    await renderApp("/registers", { backend });

    await userEvent.click(await screen.findByRole("button", { name: fi.registers.form.addTruck }));
    expect(await screen.findByRole("dialog", { name: fi.registers.form.addTruck })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: fi.registers.form.save })).toBeInTheDocument();
  });

  it("shows a load error in the form", async () => {
    const backend = backendWithRegisters();
    backend.routes["GET /register-options"] = () => empty(500);
    await renderApp("/registers", { backend });
    await userEvent.click(await screen.findByRole("button", { name: en.registers.form.addTruck }));

    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(en.registers.errors.loadFailed);
  });
});

describe("register form rules", () => {
  const truck = {
    registration: "DEMO-1",
    type: "rigid_truck" as const,
    carrier_id: CARRIER,
    length_m: "9.50",
    kerb_weight_kg: "9000",
    max_gross_weight_kg: "26000",
    axles: "3",
    fifth_wheel_from_front_m: "3.5",
    low_fifth_wheel: true,
    drawbar_hitch: true,
    max_combination_weight_kg: "",
    home_location_id: "",
  };

  it("keeps special coupling features on either type (D104)", () => {
    const { body } = validateTruck(truck);
    expect(body).toMatchObject({ fifth_wheel_from_front_m: "3.5", low_fifth_wheel: true, drawbar_hitch: true });
  });

  it("checks weights and decimals", () => {
    expect(validateTruck({ ...truck, max_combination_weight_kg: "20000" }).errors.max_combination_weight_kg).toBe(
      "registers.errors.combinationBelowGross",
    );
    expect(validateTruck({ ...truck, length_m: "9.505" }).errors.length_m).toBe("registers.errors.positiveDecimal");
    expect(
      validateTruck({ ...truck, type: "tractor", fifth_wheel_from_front_m: "12" }).errors.fifth_wheel_from_front_m,
    ).toBe("registers.errors.fifthWheelBeyondLength");
  });

  const terminal = {
    name: "Demo T",
    address: "",
    postal_code: "7010",
    city: "",
    country: "FI",
    timezone: "Europe/Helsinki",
    latitude: "62.9",
    longitude: "",
    loading_docks: "x",
    cold_storage: false,
    temperature_min: "5",
    temperature_max: "",
    reefer_plug_count: "",
    booking_required: false,
    max_vehicle_length_m: "",
    side_loading_possible: false,
    forklift_available: "" as const,
    mobile_ramp_available: "no" as const,
  };

  it("checks terminal fields", () => {
    const { errors, body } = validateTerminal(terminal);
    expect(body).toBeNull();
    expect(errors).toEqual({
      postal_code: "registers.errors.postalCodeFi",
      longitude: "registers.errors.coordinatesPair",
      loading_docks: "registers.errors.wholeNumber",
    });
  });

  it("accepts a dockless terminal (D103)", () => {
    const { errors, body } = validateTerminal({ ...terminal, postal_code: "70100", longitude: "27.7", loading_docks: "0" });
    expect(errors).toEqual({});
    expect(body?.loading_docks).toBe(0);
  });

  it("drops temperatures without cold storage", () => {
    const { body } = validateTerminal({ ...terminal, postal_code: "70100", longitude: "27.7", loading_docks: "2" });
    expect(body).toMatchObject({ temperature_min: null, temperature_max: null, latitude: "62.9", longitude: "27.7" });
    // D106: "" (not known) is null, not false.
    expect(body).toMatchObject({ forklift_available: null, mobile_ramp_available: false });
  });

  it("maps server answers to messages", () => {
    expect(saveFailure(409, { detail: "name_taken" })).toEqual({
      message: "registers.errors.nameTaken",
      fields: { name: "registers.errors.nameTaken" },
    });
    expect(saveFailure(422, { detail: [{ loc: ["body", "axles"], msg: "x" }] }).fields).toEqual({
      axles: "registers.errors.invalid",
    });
    expect(saveFailure(500, null).message).toBe("registers.errors.saveFailed");
  });
});

describe("cross-table refusals", () => {
  it("names the field for rule codes", () => {
    expect(saveFailure(422, { detail: "fixed_body_host" })).toEqual({
      message: "registers.errors.fixedBodyHost",
      fields: { type: "registers.errors.fixedBodyHost" },
    });
    expect(saveFailure(422, { detail: "home_invalid" }).fields).toEqual({
      home_location_id: "registers.errors.homeInvalid",
    });
    expect(saveFailure(409, { detail: "linehaul_active" }).message).toBe("registers.errors.linehaulActive");
    expect(saveFailure(409, { detail: "carrier_archived" }).message).toBe("registers.errors.carrierArchived");
  });
});

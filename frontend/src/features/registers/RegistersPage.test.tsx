import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { components } from "../../api/schema";
import en from "../../i18n/en.json";
import fi from "../../i18n/fi.json";
import { setLanguage } from "../../i18n";
import { PHONE_QUERY, TABLET_QUERY } from "../../layout/useMediaQuery";
import { empty, json, mockBackend, USERS, type RecordedCall } from "../../test/mockBackend";
import { renderApp } from "../../test/renderApp";
import { formatDecimal, formatRange } from "./format";

type TruckItem = components["schemas"]["TruckItem"];
type LoadUnitItem = components["schemas"]["LoadUnitItem"];
type TerminalItem = components["schemas"]["TerminalItem"];

const CARRIER = "00000000-0000-4000-8000-0000000000c1";

function truck(n: number, overrides: Partial<TruckItem> = {}): TruckItem {
  return {
    id: `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`,
    registration: `DEMO-${String(n).padStart(3, "0")}`,
    type: "tractor",
    carrier_id: CARRIER,
    carrier_name: "Demo Kuljetus Oy",
    length_m: "6.20",
    max_gross_weight_kg: 26000,
    max_combination_weight_kg: null,
    axles: 3,
    low_fifth_wheel: true,
    drawbar_hitch: false,
    home_location_name: "Demo Depot",
    archived_at: null,
    ...overrides,
  };
}

const LOAD_UNIT: LoadUnitItem = {
  id: "00000000-0000-4000-8000-0000000000b1",
  registration: "DEMO-BODY",
  type: "fixed_body",
  body_type: "box",
  carrier_id: CARRIER,
  carrier_name: "Demo Kuljetus Oy",
  truck_registration: "DEMO-RIG",
  internal_length_m: "7.20",
  ldm: null,
  pallet_places: 18,
  max_gross_weight_kg: null,
  tail_lift: true,
  side_doors: false,
  ownership: "own",
  archived_at: null,
};

const TERMINAL: TerminalItem = {
  id: "00000000-0000-4000-8000-0000000000t1",
  name: "Demo Terminal Lübeck",
  postal_code: null,
  city: "Lübeck",
  country: "DE",
  loading_docks: 6,
  cold_storage: true,
  temperature_min: "2.0",
  temperature_max: "6.0",
  reefer_plug_count: 12,
  has_coordinates: false,
  archived_at: null,
};

function page(items: unknown[], call: RecordedCall, total = items.length) {
  const query = new URL(call.path, "http://x").searchParams;
  return json({ items, total, limit: Number(query.get("limit")), offset: Number(query.get("offset")) });
}

function query(call: RecordedCall): URLSearchParams {
  return new URL(call.path, "http://x").searchParams;
}

function listCalls(backend: ReturnType<typeof mockBackend>, path: string): URLSearchParams[] {
  return backend.calls.filter((c) => c.method === "GET" && c.path.startsWith(`${path}?`)).map(query);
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

describe("registers view", () => {
  it("is in the navigation for every role, including viewers", async () => {
    const backend = mockBackend({ user: USERS.viewer });
    backend.routes["GET /trucks"] = (call) => page([], call);
    await renderApp("/", { backend });

    await userEvent.click(screen.getByRole("link", { name: en.nav.items.registers }));

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(en.registers.title);
    expect(await screen.findByText(en.registers.empty)).toBeInTheDocument();
  });

  it("lists trucks in a table with formatted values", async () => {
    const backend = mockBackend();
    backend.routes["GET /trucks"] = (call) =>
      page([truck(1), truck(2, { type: "rigid_truck", archived_at: "2026-11-30T10:00:00Z" })], call);
    await renderApp("/registers", { backend });

    const table = await screen.findByRole("table", { name: en.registers.tabs.trucks });
    const [, active, archived] = within(table).getAllByRole("row");
    if (!active || !archived) throw new Error("expected a header row and two data rows");
    expect(within(active).getByRole("rowheader")).toHaveTextContent("DEMO-001");
    expect(active).toHaveTextContent(en.registers.truckType.tractor);
    expect(active).toHaveTextContent(en.registers.features.lowFifthWheel);
    expect(active).toHaveTextContent("26,000");
    expect(archived).toHaveTextContent(en.registers.archived);
    expect(screen.getByText("2 rows")).toBeInTheDocument();

    const [first] = listCalls(backend, "/trucks");
    if (!first) throw new Error("expected a list request");
    expect(first.get("include_archived")).toBe("false");
    expect(first.get("limit")).toBe("50");
    expect(first.get("offset")).toBe("0");
    expect(first.has("search")).toBe(false);
  });

  it("searches, filters by type and includes archived rows on request", async () => {
    const backend = mockBackend();
    backend.routes["GET /trucks"] = (call) => page([truck(1)], call);
    await renderApp("/registers", { backend });
    await screen.findByRole("table");

    await userEvent.type(screen.getByLabelText(en.registers.search), "DEMO");
    await waitFor(() => {
      expect(listCalls(backend, "/trucks").at(-1)?.get("search")).toBe("DEMO");
    });
    // Typing is debounced: no request per key press.
    expect(listCalls(backend, "/trucks").filter((q) => q.has("search")).map((q) => q.get("search"))).toEqual([
      "DEMO",
    ]);

    await userEvent.selectOptions(screen.getByLabelText(en.registers.filters.type), "rigid_truck");
    await waitFor(() => {
      expect(listCalls(backend, "/trucks").at(-1)?.get("type")).toBe("rigid_truck");
    });

    await userEvent.click(screen.getByLabelText(en.registers.includeArchived));
    await waitFor(() => {
      expect(listCalls(backend, "/trucks").at(-1)?.get("include_archived")).toBe("true");
    });
  });

  it("pages through results and starts from the first page after a new search", async () => {
    const backend = mockBackend();
    backend.routes["GET /trucks"] = (call) => {
      const offset = Number(query(call).get("offset"));
      return page([truck(offset + 1)], call, 120);
    };
    await renderApp("/registers", { backend });

    const pager = await screen.findByRole("navigation", { name: en.registers.pagination });
    expect(within(pager).getByRole("button", { name: en.registers.previous })).toBeDisabled();
    expect(pager).toHaveTextContent("1–50 of 120");

    await userEvent.click(within(pager).getByRole("button", { name: en.registers.next }));
    expect(await screen.findByText("51–100 of 120")).toBeInTheDocument();
    expect(listCalls(backend, "/trucks").at(-1)?.get("offset")).toBe("50");

    await userEvent.type(screen.getByLabelText(en.registers.search), "X");
    await waitFor(() => {
      const last = listCalls(backend, "/trucks").at(-1);
      expect(last?.get("search")).toBe("X");
      expect(last?.get("offset")).toBe("0");
    });
  });

  it("shows an error with a retry", async () => {
    const backend = mockBackend();
    let fail = true;
    backend.routes["GET /trucks"] = (call) => (fail ? empty(500) : page([truck(1)], call));
    await renderApp("/registers", { backend });

    expect(await screen.findByRole("alert")).toHaveTextContent(en.registers.error);
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: en.registers.retry }));
    expect(await screen.findByRole("table")).toBeInTheDocument();
  });

  it("lists load units and terminals on their tabs", async () => {
    const backend = mockBackend();
    backend.routes["GET /trucks"] = (call) => page([], call);
    backend.routes["GET /load-units"] = (call) => page([LOAD_UNIT], call);
    backend.routes["GET /terminals"] = (call) => page([TERMINAL], call);
    await renderApp("/registers", { backend });

    await userEvent.click(screen.getByRole("tab", { name: en.registers.tabs.loadUnits }));
    const units = await screen.findByRole("table", { name: en.registers.tabs.loadUnits });
    expect(units).toHaveTextContent(en.registers.loadUnitType.fixed_body);
    expect(units).toHaveTextContent("DEMO-RIG");
    expect(units).toHaveTextContent(en.registers.features.tailLift);

    await userEvent.selectOptions(screen.getByLabelText(en.registers.filters.bodyType), "reefer");
    await waitFor(() => {
      expect(listCalls(backend, "/load-units").at(-1)?.get("body_type")).toBe("reefer");
    });

    await userEvent.click(screen.getByRole("tab", { name: en.registers.tabs.terminals }));
    const terminals = await screen.findByRole("table", { name: en.registers.tabs.terminals });
    expect(terminals).toHaveTextContent("Demo Terminal Lübeck");
    expect(terminals).toHaveTextContent("2.0 … 6.0");
    // D101: missing coordinates are shown, not guessed.
    expect(terminals).toHaveTextContent(en.registers.locationMissing);
  });

  it("shows cards instead of a table on a phone (D81)", async () => {
    setPhone();
    const backend = mockBackend();
    backend.routes["GET /trucks"] = (call) => page([truck(1)], call);
    await renderApp("/registers", { backend });

    const cards = await screen.findByRole("list", { name: en.registers.tabs.trucks });
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    const card = within(cards).getByRole("listitem");
    expect(within(card).getByRole("heading", { level: 3 })).toHaveTextContent("DEMO-001");
    expect(card).toHaveTextContent(en.registers.columns.carrier);
    expect(card).toHaveTextContent("Demo Kuljetus Oy");
  });

  it("is translated to Finnish", async () => {
    await setLanguage("fi");
    const backend = mockBackend();
    backend.routes["GET /trucks"] = (call) => page([truck(1)], call);
    await renderApp("/registers", { backend });

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(fi.registers.title);
    const table = await screen.findByRole("table", { name: fi.registers.tabs.trucks });
    expect(table).toHaveTextContent(fi.registers.truckType.tractor);
    expect(table).toHaveTextContent("6,20");
  });
});

describe("register formatting", () => {
  it("keeps the decimals the API sent and localises them", () => {
    expect(formatDecimal("13.60", "en")).toBe("13.60");
    expect(formatDecimal("13.60", "fi")).toBe("13,60");
    expect(formatDecimal("8", "en")).toBe("8");
    expect(formatDecimal(null, "en")).toBeNull();
  });

  it("formats temperature ranges and single bounds", () => {
    expect(formatRange("-25.0", "-18.0", "en")).toBe("-25.0 … -18.0");
    expect(formatRange(null, "6.0", "en")).toBe("6.0");
    expect(formatRange(null, null, "en")).toBeNull();
  });
});

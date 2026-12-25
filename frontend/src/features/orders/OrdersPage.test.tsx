import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import en from "../../i18n/en.json";
import { PHONE_QUERY, TABLET_QUERY } from "../../layout/useMediaQuery";
import { DEPARTMENTS, empty, json, mockBackend, USERS, type RecordedCall } from "../../test/mockBackend";
import { currentLocation, renderApp } from "../../test/renderApp";
import { CUSTOMER_ID, listItem, ORDER_ID } from "./fixtures";
import { localIsoDate } from "./pickupRange";

function query(call: RecordedCall): URLSearchParams {
  return new URL(call.path, "http://x").searchParams;
}

function page(items: unknown[], call: RecordedCall, total = items.length) {
  const q = query(call);
  return json({ items, total, limit: Number(q.get("limit")), offset: Number(q.get("offset")) });
}

function orderCalls(backend: ReturnType<typeof mockBackend>): URLSearchParams[] {
  return backend.calls.filter((c) => c.method === "GET" && c.path.startsWith("/orders?")).map(query);
}

function lastOrderCall(backend: ReturnType<typeof mockBackend>): URLSearchParams {
  const last = orderCalls(backend).at(-1);
  if (!last) throw new Error("expected an orders request");
  return last;
}

function setMedia(queries: string[]) {
  const matching = new Set(queries);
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

const DRAFT = listItem({
  id: "00000000-0000-4000-8000-0000000000a2",
  order_code: null,
  status: "draft",
  load_type: null,
  quantity: null,
  weight_kg: null,
  ldm: null,
  has_dangerous_goods: true,
  has_temperature: true,
  has_active_hold: true,
});

describe("orders list", () => {
  it("is in the navigation for viewers and lists orders with the D130 columns", async () => {
    const backend = mockBackend({ user: USERS.viewer });
    backend.routes["GET /orders"] = (call) => page([listItem(), DRAFT], call);
    await renderApp("/", { backend });

    await userEvent.click(screen.getByRole("link", { name: en.nav.items.orders }));

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(en.orders.title);
    const table = await screen.findByRole("table", { name: en.orders.title });
    const [, open, draft] = within(table).getAllByRole("row");
    if (!open || !draft) throw new Error("expected a header row and two data rows");
    expect(within(open).getByRole("link", { name: "FF-000001" })).toHaveAttribute("href", `/orders/${ORDER_ID}`);
    expect(open).toHaveTextContent(en.orders.status.open);
    expect(open).toHaveTextContent("Demo Paper Oy");
    expect(open).toHaveTextContent("Demo Paper Mill Site, Kotka, FI");
    expect(open).toHaveTextContent("12/15 06:00–12:00");
    expect(open).toHaveTextContent("Demo Papier Lager Site, DE");
    expect(open).toHaveTextContent("TERMIN");
    expect(open).toHaveTextContent("20 / 5,000 / 8.0");
    expect(within(draft).getByRole("link", { name: en.orders.draftCode })).toBeInTheDocument();
    expect(draft).toHaveTextContent(en.orders.status.draft);
    expect(draft).toHaveTextContent(en.orders.marks.adrLong);
    expect(draft).toHaveTextContent(en.orders.marks.thermoLong);
    expect(draft).toHaveTextContent(en.orders.marks.holdLong);
    expect(screen.getByText("2 orders")).toBeInTheDocument();

    const first = lastOrderCall(backend);
    expect(first.get("include_closed")).toBe("false");
    expect(first.get("limit")).toBe("50");
    expect(first.get("offset")).toBe("0");
    expect(first.has("status")).toBe(false);
    expect(first.has("pickup_from")).toBe(false);
  });

  it("shows a part of a kilo when there is one", async () => {
    const backend = mockBackend({ user: USERS.viewer });
    backend.routes["GET /orders"] = (call) => page([listItem({ weight_kg: "5000.50" })], call);
    await renderApp("/orders", { backend });
    expect(await screen.findByRole("table")).toHaveTextContent("20 / 5,000.50 / 8.0");
    // a viewer copies nothing
    expect(screen.queryByRole("button", { name: en.orders.copy.rowLabel.replace("{{code}}", "FF-000001") })).not.toBeInTheDocument();
  });

  it("says that a search covers the closed orders, instead of the checkbox (D138)", async () => {
    const backend = mockBackend({ user: USERS.viewer });
    backend.routes["GET /orders"] = (call) => page([listItem()], call);
    await renderApp("/orders", { backend });
    await screen.findByRole("table");
    expect(screen.getByLabelText(en.orders.filters.includeClosed)).toBeInTheDocument();
    expect(screen.queryByText(en.orders.filters.searchCoversClosed)).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(en.orders.filters.search), "demo");
    expect(await screen.findByText(en.orders.filters.searchCoversClosed)).toBeInTheDocument();
    expect(screen.queryByLabelText(en.orders.filters.includeClosed)).not.toBeInTheDocument();
    expect(screen.getByText(en.orders.filters.statusEvery)).toBeInTheDocument();
    expect(lastOrderCall(backend).get("search")).toBe("demo");
  });

  it.each([["table", []], ["cards", [PHONE_QUERY, TABLET_QUERY]]])("copies an order from the list (%s)", async (_, media) => {
    setMedia(media);
    const backend = mockBackend({ user: USERS.planner });
    backend.routes["GET /orders"] = (call) => page([listItem(), DRAFT], call);
    backend.routes[`POST /orders/${ORDER_ID}/copy`] = () => json({ id: DRAFT.id }, 201);
    await renderApp("/orders", { backend });
    const user = userEvent.setup();

    expect(await screen.findByRole("button", { name: en.orders.copy.rowLabelDraft.replace("{{customer}}", "Demo Paper Oy") })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: en.orders.copy.rowLabel.replace("{{code}}", "FF-000001") }));
    const dialog = screen.getByRole("dialog", { name: en.orders.copy.title.replace("{{code}}", "FF-000001") });
    await user.click(within(dialog).getByRole("button", { name: en.orders.copy.submit }));
    await waitFor(() => {
      expect(currentLocation()).toBe(`/orders/${DRAFT.id}?edit=1`);
    });
    const [call] = backend.callsTo("POST", `/orders/${ORDER_ID}/copy`);
    // everything may be left empty
    expect(JSON.parse(call?.body ?? "")).toEqual({ pickup: {}, delivery: {}, customer_reference: null });
    vi.unstubAllGlobals();
  });

  it("gives every status its D51 colour group", async () => {
    const backend = mockBackend();
    backend.routes["GET /orders"] = (call) =>
      page(
        [
          listItem({ id: "00000000-0000-4000-8000-000000000001", status: "routed" }),
          listItem({ id: "00000000-0000-4000-8000-000000000002", status: "in_transit" }),
          listItem({ id: "00000000-0000-4000-8000-000000000003", status: "rejected" }),
        ],
        call,
      );
    await renderApp("/orders", { backend });

    const table = await screen.findByRole("table");
    expect(within(table).getByText(en.orders.status.routed)).toHaveAttribute("data-tone", "status-open");
    expect(within(table).getByText(en.orders.status.in_transit)).toHaveAttribute("data-tone", "status-in-progress");
    expect(within(table).getByText(en.orders.status.rejected)).toHaveAttribute("data-tone", "status-cancelled");
  });

  it("filters by department and direction, and shows both on the rows (D141)", async () => {
    const backend = mockBackend({ user: USERS.viewer });
    const archived = "00000000-0000-4000-8000-0000000000f9";
    backend.routes["GET /orders"] = (call) =>
      page([listItem(), { ...DRAFT, department: { id: archived, name: "Demo Old", archived: true }, direction: null }], call);
    backend.routes["GET /departments"] = () =>
      json({
        items: [
          { id: DEPARTMENTS[0].id, name: DEPARTMENTS[0].name, sort_order: 1, archived_at: null },
          { id: archived, name: "Demo Old", sort_order: 1, archived_at: "2026-12-01T10:00:00Z" },
        ],
        total: 2,
        limit: 200,
        offset: 0,
      });
    await renderApp("/orders", { backend });
    const table = await screen.findByRole("table");
    const [, open, draft] = within(table).getAllByRole("row");
    expect(open).toHaveTextContent(`Yleisrahti, kansainvälinen${en.orders.direction.export}`);
    expect(draft).toHaveTextContent(`Demo Old${en.orders.archived}`);

    const department = screen.getByLabelText(en.orders.filters.department);
    await within(department).findByRole("option", { name: `Demo Old (${en.orders.archived})` });
    await userEvent.selectOptions(department, archived);
    await userEvent.selectOptions(screen.getByLabelText(en.orders.filters.direction), "foreign");
    await waitFor(() => {
      expect(lastOrderCall(backend).get("department_id")).toBe(archived);
      expect(lastOrderCall(backend).get("direction")).toBe("foreign");
    });
    expect(currentLocation()).toBe(`/orders?department=${archived}&direction=foreign`);

    await userEvent.selectOptions(department, en.orders.filters.departmentNone);
    await waitFor(() => {
      expect(lastOrderCall(backend).get("without_department")).toBe("true");
    });
    expect(lastOrderCall(backend).has("department_id")).toBe(false);
  });

  it("names an unknown department in the URL instead of showing its id", async () => {
    const backend = mockBackend();
    backend.routes["GET /orders"] = (call) => page([], call);
    await renderApp("/orders?department=00000000-0000-4000-8000-00000000dead", { backend });

    const option = await screen.findByRole("option", { name: en.orders.filters.departmentUnknown });
    expect((option as HTMLOptionElement).selected).toBe(true);
  });

  it("drops malformed filters from the URL and keeps the list when the departments fail", async () => {
    const backend = mockBackend();
    backend.routes["GET /orders"] = (call) => page([listItem()], call);
    backend.routes["GET /departments"] = () => empty(500);
    await renderApp("/orders?department=x&direction=sideways", { backend });

    expect(await screen.findByRole("table")).toBeInTheDocument();
    expect(await screen.findByRole("alert")).toHaveTextContent(en.departments.error);
    expect(lastOrderCall(backend).has("department_id")).toBe(false);
    expect(lastOrderCall(backend).has("direction")).toBe(false);
  });

  it("filters by status, load type, pickup date and search, and keeps the filters in the URL", async () => {
    const backend = mockBackend();
    backend.routes["GET /orders"] = (call) => page([listItem()], call);
    await renderApp("/orders", { backend });
    await screen.findByRole("table");

    await userEvent.click(screen.getByText(en.orders.filters.statusAll));
    await userEvent.click(screen.getByRole("checkbox", { name: en.orders.status.open }));
    await userEvent.click(screen.getByRole("checkbox", { name: en.orders.status.draft }));
    await waitFor(() => {
      expect(lastOrderCall(backend).getAll("status")).toEqual(["draft", "open"]);
    });
    // a status filter replaces "show closed" (the API ignores include_closed then)
    expect(screen.queryByRole("checkbox", { name: en.orders.filters.includeClosed })).not.toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText(en.orders.filters.loadType), "FTL");
    await waitFor(() => {
      expect(lastOrderCall(backend).get("load_type")).toBe("FTL");
    });

    await userEvent.selectOptions(screen.getByLabelText(en.orders.filters.pickup), "today");
    const today = localIsoDate(new Date());
    await waitFor(() => {
      expect(lastOrderCall(backend).get("pickup_from")).toBe(today);
    });
    expect(lastOrderCall(backend).get("pickup_to")).toBe(today);

    await userEvent.type(screen.getByLabelText(en.orders.filters.search), "DEMO-REF");
    await waitFor(() => {
      expect(lastOrderCall(backend).get("search")).toBe("DEMO-REF");
    });
    expect(currentLocation()).toBe("/orders?status=draft&status=open&load_type=FTL&pickup=today&q=DEMO-REF");
  });

  it("takes a custom pickup range with open ends", async () => {
    const backend = mockBackend();
    backend.routes["GET /orders"] = (call) => page([], call);
    await renderApp("/orders", { backend });
    await screen.findByText(en.orders.empty);

    await userEvent.selectOptions(screen.getByLabelText(en.orders.filters.pickup), "custom");
    const from = screen.getByLabelText(en.orders.filters.pickupFrom);
    await userEvent.type(from, "2026-12-20");
    await waitFor(() => {
      expect(lastOrderCall(backend).get("pickup_from")).toBe("2026-12-20");
    });
    expect(lastOrderCall(backend).has("pickup_to")).toBe(false);
  });

  it("restores the filters from the URL, e.g. when coming back from an order", async () => {
    const backend = mockBackend();
    backend.routes["GET /orders"] = (call) => page([], call);
    await renderApp(`/orders?pickup=week&closed=1&customer=${CUSTOMER_ID}&customer_name=Demo%20Paper%20Oy`, { backend });
    await screen.findByText(en.orders.empty);

    const call = lastOrderCall(backend);
    const now = new Date();
    expect(call.get("pickup_from")).toBe(localIsoDate(now));
    expect(call.get("pickup_to")).toBe(localIsoDate(new Date(now.getFullYear(), now.getMonth(), now.getDate() + 6)));
    expect(call.get("include_closed")).toBe("true");
    expect(call.get("customer_id")).toBe(CUSTOMER_ID);
    expect(screen.getByRole("checkbox", { name: en.orders.filters.includeClosed })).toBeChecked();
    expect(screen.getByText("Demo Paper Oy")).toBeInTheDocument();
  });

  it("ignores a malformed customer id in the URL", async () => {
    const backend = mockBackend();
    backend.routes["GET /orders"] = (call) => page([], call);
    await renderApp("/orders?customer=not-an-id&customer_name=Demo", { backend });
    await screen.findByText(en.orders.empty);

    expect(lastOrderCall(backend).has("customer_id")).toBe(false);
    expect(screen.getByLabelText(en.orders.filters.customer)).toHaveValue("");
  });

  it("picks a customer from the lookup and clears it", async () => {
    const backend = mockBackend();
    backend.routes["GET /orders"] = (call) => page([listItem()], call);
    backend.routes["GET /lookups/customers"] = () =>
      json({
        items: [
          {
            id: CUSTOMER_ID,
            name: "Demo Paper Oy",
            type: "customer",
            country: "FI",
            city: "Kotka",
            is_occasional: false,
            po_required: false,
            customer_reference_required: false,
            default_delivery_time_type: null,
          },
        ],
      });
    await renderApp("/orders", { backend });
    await screen.findByRole("table");

    await userEvent.type(screen.getByLabelText(en.orders.filters.customer), "Demo");
    await userEvent.click(await screen.findByRole("button", { name: /Demo Paper Oy/ }));
    await waitFor(() => {
      expect(lastOrderCall(backend).get("customer_id")).toBe(CUSTOMER_ID);
    });
    const lookup = backend.calls.find((c) => c.path.startsWith("/lookups/customers?"));
    if (!lookup) throw new Error("expected a lookup");
    expect(query(lookup).get("search")).toBe("Demo");

    await userEvent.click(screen.getByRole("button", { name: "Clear customer filter Demo Paper Oy" }));
    await waitFor(() => {
      expect(lastOrderCall(backend).has("customer_id")).toBe(false);
    });
  });

  it("pages through the list", async () => {
    const backend = mockBackend();
    backend.routes["GET /orders"] = (call) => page([listItem()], call, 120);
    await renderApp("/orders", { backend });
    await screen.findByRole("table");

    await userEvent.click(screen.getByRole("button", { name: en.registers.next }));
    await waitFor(() => {
      expect(lastOrderCall(backend).get("offset")).toBe("50");
    });
  });

  it("shows an error with a retry", async () => {
    const backend = mockBackend();
    let fail = true;
    backend.routes["GET /orders"] = (call) => (fail ? empty(500) : page([listItem()], call));
    await renderApp("/orders", { backend });

    expect(await screen.findByRole("alert")).toHaveTextContent(en.orders.error);
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: en.orders.retry }));
    expect(await screen.findByRole("table")).toBeInTheDocument();
  });

  it.each([
    ["desktop", []],
    ["tablet", [TABLET_QUERY]],
    ["phone", [PHONE_QUERY, TABLET_QUERY]],
  ])("tells what the search found when the row does not show it, at the %s width (D138)", async (_, media) => {
    setMedia(media);
    const backend = mockBackend();
    backend.routes["GET /orders"] = (call) =>
      page(
        [
          listItem({ match: { field: "pickup_reference", value: "12345" } }),
          listItem({ id: "00000000-0000-4000-8000-0000000000a9", match: { field: "consignee_customer_id", value: "Demo Papier GmbH" } }),
        ],
        call,
      );
    await renderApp("/orders?q=demo", { backend });
    expect(await screen.findByText("Loading reference: 12345")).toBeInTheDocument();
    expect(screen.getByText("Consignee: Demo Papier GmbH")).toBeInTheDocument();
  });

  it("shows cards on a phone (D81)", async () => {
    setMedia([PHONE_QUERY, TABLET_QUERY]);
    const backend = mockBackend();
    backend.routes["GET /orders"] = (call) => page([listItem()], call);
    await renderApp("/orders", { backend });

    const cards = await screen.findByRole("list", { name: en.orders.title });
    const [card] = within(cards).getAllByRole("listitem");
    if (!card) throw new Error("expected a card");
    expect(within(card).getByRole("link", { name: "FF-000001" })).toBeInTheDocument();
    expect(card).toHaveTextContent(en.orders.columns.pickup);
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("keeps the table on a tablet", async () => {
    setMedia([TABLET_QUERY]);
    const backend = mockBackend();
    backend.routes["GET /orders"] = (call) => page([listItem()], call);
    await renderApp("/orders", { backend });

    expect(await screen.findByRole("table", { name: en.orders.title })).toBeInTheDocument();
  });
});

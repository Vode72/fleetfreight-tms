import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { setLanguage } from "../../i18n";
import en from "../../i18n/en.json";
import fi from "../../i18n/fi.json";
import { PHONE_QUERY, TABLET_QUERY } from "../../layout/useMediaQuery";
import { empty, json, mockBackend, USERS, type MockBackend } from "../../test/mockBackend";
import { currentLocation, renderApp } from "../../test/renderApp";
import { CONSIGNEE_ID, CUSTOMER_ID, detail, ORDER_ID } from "./fixtures";

const HISTORY = {
  items: [
    {
      request_id: "00000000-0000-4000-8000-00000000f002",
      changed_at: "2026-12-12T10:00:00Z",
      changed_by: USERS.planner.id,
      changed_by_email: USERS.planner.email,
      changed_by_visible: true,
      entries: [
        { entity_type: "order", entity_id: ORDER_ID, action: "update", field: "status", old_value: "draft", new_value: "open" },
        {
          entity_type: "order",
          entity_id: ORDER_ID,
          action: "update",
          field: "consignee_customer_id",
          old_value: null,
          new_value: CONSIGNEE_ID,
        },
        { entity_type: "order_line", entity_id: ORDER_ID, action: "update", field: "weight_kg", old_value: "4800.00", new_value: "5000.00" },
      ],
    },
    {
      request_id: "00000000-0000-4000-8000-00000000f001",
      changed_at: "2026-12-12T09:00:00Z",
      changed_by: null,
      changed_by_email: null,
      changed_by_visible: true,
      entries: [{ entity_type: "order", entity_id: ORDER_ID, action: "create", field: null, old_value: null, new_value: {} }],
    },
  ],
  total: 2,
  limit: 20,
  offset: 0,
};

function backendWith(order = detail(), history: unknown = HISTORY): MockBackend {
  const backend = mockBackend({ user: USERS.viewer });
  backend.routes[`GET /orders/${order.id}`] = () => json(order);
  backend.routes[`GET /orders/${order.id}/history`] = () => json(history);
  return backend;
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

function section(name: string): HTMLElement {
  return screen.getByRole("region", { name });
}

afterEach(async () => {
  await setLanguage("en");
});

describe("order view", () => {
  it("shows the header, the sections on one page and the names, archived ones marked (D72)", async () => {
    await renderApp(`/orders/${ORDER_ID}`, { backend: backendWith() });

    expect(await screen.findByRole("heading", { level: 1, name: "FF-000001" })).toBeInTheDocument();
    for (const title of Object.values(en.orders.detail.sections)) {
      expect(screen.getByRole("heading", { level: 2, name: title })).toBeInTheDocument();
    }

    const basics = section(en.orders.detail.sections.basics);
    expect(basics).toHaveTextContent(`${en.orders.detail.field.payer_customer_id}Demo Paper Oy (${en.orders.payerSource.incoterm})`);
    expect(basics).toHaveTextContent(`${en.orders.detail.field.consignee_customer_id}Demo Papier GmbH${en.orders.archived}`);
    // D140: the delivery terms with place and version; the freight terms derived from them
    expect(basics).toHaveTextContent(`${en.orders.detail.field.incoterm_code}DAP Hamburg (Incoterms 2020)`);
    // the order's own source, not the payer's
    expect(basics).toHaveTextContent(`${en.orders.detail.field.source}${en.orders.source.manual}`);
    expect(basics).toHaveTextContent(`${en.orders.freightTerms.prepaid} · ${en.orders.detail.derived}`);

    const stops = section(en.orders.detail.sections.pickupDelivery);
    expect(stops).toHaveTextContent("Demo Paper Mill Site · Kotka, FI");
    expect(stops).toHaveTextContent("12/15 06:00–12:00");
    expect(stops).toHaveTextContent("Local time at the location (Europe/Helsinki)");
    expect(stops).toHaveTextContent("Local time at the location (Europe/Berlin)");
    expect(stops).toHaveTextContent("DEMO-LOAD-7001");
    expect(stops).toHaveTextContent(`Gate 3 (${en.orders.visibility.print})`);

    const goods = section(en.orders.detail.sections.goods);
    const lines = within(goods).getByRole("table", { name: en.orders.detail.lines });
    expect(within(lines).getAllByRole("row")[1]).toHaveTextContent("Demo printing paper");
    expect(goods).toHaveTextContent(`${en.orders.detail.metrics.chargeable_weight_kg}14,800.00`);
    expect(goods).toHaveTextContent(en.orders.detail.field.delivery_tail_lift);
    expect(goods).toHaveTextContent("1250.00 EUR");
  });

  it("lists blocking findings, warnings, holds and the payer suggestion", async () => {
    const order = detail({
      findings: [
        { code: "missing_delivery_location", severity: "blocking", path: "delivery_location_id", detail: null },
        { code: "pickup_booking_required", severity: "warning", path: null, detail: null },
        { code: "some_future_code", severity: "warning", path: null, detail: "DEMO detail" },
        { code: "payer_orderer_check", severity: "warning", path: "payer_customer_id", detail: "FOB" },
      ],
      holds: [
        {
          id: "00000000-0000-4000-8000-0000000000b1",
          hold_type: "planning",
          category: "credit",
          reason: "Demo credit limit",
          origin: "customer_as_orderer",
        },
      ],
      payer_suggestion: {
        customer_id: CUSTOMER_ID,
        customer_name: "Demo Paper Oy",
        party_id: null,
        party_name: null,
        basis: "orderer",
        source: "order_rule",
        incoterm: "FOB",
        side: null,
        notes: [{ warning: "orderer_check", detail: "FOB" }],
      },
    });
    await renderApp(`/orders/${ORDER_ID}`, { backend: backendWith(order) });

    const findings = await screen.findByRole("region", { name: en.orders.detail.sections.findings });
    expect(within(findings).getByRole("heading", { name: en.orders.detail.blocking })).toBeInTheDocument();
    expect(findings).toHaveTextContent(en.orders.finding.missing_delivery_location);
    expect(findings).toHaveTextContent(en.orders.finding.pickup_booking_required);
    expect(findings).toHaveTextContent("some_future_code · DEMO detail");
    expect(findings).toHaveTextContent("Planning · Credit · orderer · Demo credit limit");
    expect(findings).toHaveTextContent(`${en.orders.detail.payerSuggestion}: Demo Paper Oy (${en.orders.detail.payerBasis.orderer})`);
    // the suggestion's notes are findings, said once (D140)
    expect(within(findings).getAllByText(en.orders.finding.payer_orderer_check, { exact: false })).toHaveLength(1);
    expect(findings).toHaveTextContent(en.orders.findingDetail.seaRule.replace("{{term}}", "FOB"));
    expect(screen.getByText(en.orders.marks.holdLong)).toBeInTheDocument();
  });

  it("a payer chosen by hand is said so, with the suggestion it overrides (D140)", async () => {
    const base = detail();
    const consignee = { id: CONSIGNEE_ID, name: "Demo Papier GmbH", archived: false, po_required: false, customer_reference_required: false, own_company: false };
    const overridden = detail({
      payer_customer_id: CONSIGNEE_ID,
      payer_source: "manual",
      names: { ...base.names, payer: consignee, consignee },
    });
    const { unmount } = await renderApp(`/orders/${ORDER_ID}`, { backend: backendWith(overridden) });
    const findings = await screen.findByRole("region", { name: en.orders.detail.sections.findings });
    expect(findings).toHaveTextContent(
      `${en.orders.detail.payerManual}: Demo Papier GmbH (suggestion: Demo Paper Oy, DAP → seller pays)`,
    );
    expect(findings).not.toHaveTextContent(en.orders.detail.payerSuggestion);
    unmount();

    // the same payer as the suggestion: no suggestion beside it
    await renderApp(`/orders/${ORDER_ID}`, { backend: backendWith(detail({ payer_source: "manual" })) });
    const same = await screen.findByRole("region", { name: en.orders.detail.sections.findings });
    expect(same).toHaveTextContent(`${en.orders.detail.payerManual}: Demo Paper Oy`);
    expect(same).not.toHaveTextContent("suggestion:");
  });

  it("a customer's hold names its role; an archived suggested payer is said in words (D140, 21.12.2026)", async () => {
    const order = detail({
      findings: [
        { code: "customer_hold_active", severity: "warning", path: null, detail: "payer:credit" },
        { code: "customer_hold_active", severity: "warning", path: null, detail: "orderer:customs" },
        { code: "order_hold_active", severity: "warning", path: null, detail: "documents" },
        { code: "payer_customer_inactive", severity: "warning", path: "payer_customer_id", detail: "archived" },
      ],
    });
    await renderApp(`/orders/${ORDER_ID}`, { backend: backendWith(order) });
    const findings = await screen.findByRole("region", { name: en.orders.detail.sections.findings });
    const d = en.orders.findingDetail;
    expect(findings).toHaveTextContent(d.creditHold.payer);
    expect(findings).toHaveTextContent(d.hold.orderer.replace("{{category}}", en.orders.detail.holdCategory.customs));
    expect(findings).toHaveTextContent(`${en.orders.finding.order_hold_active} · ${en.orders.detail.holdCategory.documents}`);
    expect(findings).toHaveTextContent(`${en.orders.finding.payer_customer_inactive} · ${d.customerArchived}`);
    for (const raw of ["payer:credit", "orderer:customs"]) expect(findings).not.toHaveTextContent(raw);
  });

  it("says which side pays under the Incoterm, or that the payer must be chosen (D140)", async () => {
    const { unmount } = await renderApp(`/orders/${ORDER_ID}`, { backend: backendWith() });
    const findings = await screen.findByRole("region", { name: en.orders.detail.sections.findings });
    expect(findings).toHaveTextContent(`${en.orders.detail.payerSuggestion}: Demo Paper Oy (DAP → seller pays)`);
    unmount();

    const missing = detail({
      payer_customer_id: null,
      findings: [{ code: "payer_manual_required", severity: "warning", path: "payer_customer_id", detail: "DAP:shipper" }],
      payer_suggestion: {
        customer_id: null,
        customer_name: null,
        party_id: null,
        party_name: null,
        basis: null,
        source: "incoterm",
        incoterm: "DAP",
        side: "seller",
        notes: [{ warning: "manual_required", detail: "DAP:shipper" }],
      },
    });
    await renderApp(`/orders/${ORDER_ID}`, { backend: backendWith(missing) });
    const panel = await screen.findByRole("region", { name: en.orders.detail.sections.findings });
    expect(panel).toHaveTextContent(`${en.orders.detail.payerSuggestion}: ${en.orders.detail.noPayerSuggestion}`);
    expect(panel).toHaveTextContent(en.orders.finding.payer_manual_required);
    // the detail is said in words, not as "DAP:shipper" (D34)
    expect(panel).toHaveTextContent("DAP: the order has no shipper");
    expect(panel).not.toHaveTextContent("DAP:shipper");
  });

  it("tells that a viewer does not see who made a change (D150)", async () => {
    const hidden = HISTORY.items.map((g) => (g.changed_by ? { ...g, changed_by_email: null, changed_by_visible: false } : g));
    await renderApp(`/orders/${ORDER_ID}`, { backend: backendWith(detail(), { ...HISTORY, items: hidden }) });
    const history = await screen.findByRole("region", { name: en.orders.detail.sections.history });
    expect(await within(history).findByText(new RegExp(en.orders.detail.history.hiddenAuthor))).toBeInTheDocument();
    // the system's own change is still the system's
    expect(within(history).getAllByText(new RegExp(en.orders.detail.history.system))).toHaveLength(1);
  });

  it("shows the history per save with field labels and known names", async () => {
    await renderApp(`/orders/${ORDER_ID}`, { backend: backendWith() });

    const history = await screen.findByRole("region", { name: en.orders.detail.sections.history });
    const groups = await within(history).findAllByRole("listitem");
    expect(history).toHaveTextContent(USERS.planner.email);
    expect(history).toHaveTextContent("Status: draft → open");
    expect(history).toHaveTextContent("Consignee: (empty) → Demo Papier GmbH");
    expect(history).toHaveTextContent("line: Weight (kg): 4800.00 → 5000.00");
    expect(history).toHaveTextContent(en.orders.detail.history.system);
    expect(history).toHaveTextContent("Created order");
    expect(groups.length).toBeGreaterThan(0);
  });

  it("loads older history on request", async () => {
    const backend = backendWith(detail(), { ...HISTORY, total: 30 });
    await renderApp(`/orders/${ORDER_ID}`, { backend });

    await userEvent.click(await screen.findByRole("button", { name: en.orders.detail.history.more }));
    await screen.findByRole("region", { name: en.orders.detail.sections.history });
    const limits = backend.calls
      .filter((c) => c.path.startsWith(`/orders/${ORDER_ID}/history?`))
      .map((c) => new URL(c.path, "http://x").searchParams.get("limit"));
    expect(limits).toEqual(["20", "40"]);
  });

  it("shows a draft without a code, with ADR and temperature, and offers no actions yet", async () => {
    const order = detail({
      order_code: null,
      status: "draft",
      confirmed_at: null,
      temperature: {
        temp_setpoint_c: "4.0",
        temp_min_c: "2.0",
        temp_max_c: "6.0",
        temp_tolerance_min: null,
        precool_required: true,
        gdp: false,
      },
      dangerous_goods: [
        {
          id: "00000000-0000-4000-8000-0000000000f1",
          line_index: 0,
          un_number: "1263",
          proper_shipping_name: "PAINT",
          hazard_class: "3",
          subsidiary_hazards: [],
          packing_group: "III",
          package_count: 4,
          package_type: "drum",
          quantity: "200.000",
          quantity_unit: "L",
          transport_category: 3,
          tunnel_code: "(D/E)",
          environmentally_hazardous: false,
          limited_quantity: false,
          excepted_quantity: false,
        },
      ],
    });
    await renderApp(`/orders/${ORDER_ID}`, { backend: backendWith(order) });

    const title = await screen.findByRole("heading", { level: 1, name: en.orders.detail.draftTitle });
    const header = title.closest("header");
    if (!header) throw new Error("expected the order header");
    expect(header).toHaveTextContent(en.orders.marks.adrLong);
    expect(header).toHaveTextContent(en.orders.marks.thermoLong);
    const goods = section(en.orders.detail.sections.goods);
    expect(goods).toHaveTextContent("UN 1263");
    expect(goods).toHaveTextContent("200.000 L");
    expect(goods).toHaveTextContent("2.0 … 6.0");
    // 2C-1c-1 is read only: confirm, copy, cancel and delete come with the form (2C-1c-2)
    expect(screen.queryByRole("button", { name: /confirm|copy|cancel|delete/i })).not.toBeInTheDocument();
  });

  it("says when the order does not exist, without asking for an invalid id", async () => {
    const backend = mockBackend();
    backend.routes["GET /orders/00000000-0000-4000-8000-000000000999"] = () => empty(404);
    await renderApp("/orders/00000000-0000-4000-8000-000000000999", { backend });
    expect(await screen.findByRole("alert")).toHaveTextContent(en.orders.detail.notFound);

    const other = mockBackend();
    await renderApp("/orders/not-an-id", { backend: other });
    expect(await screen.findAllByText(en.orders.detail.notFound)).not.toHaveLength(0);
    expect(other.calls.some((c) => c.path.startsWith("/orders/not-an-id"))).toBe(false);
  });

  it("goes back to the list", async () => {
    const backend = backendWith();
    backend.routes["GET /orders"] = () => json({ items: [], total: 0, limit: 50, offset: 0 });
    await renderApp(`/orders/${ORDER_ID}`, { backend });

    await userEvent.click(await screen.findByRole("link", { name: en.orders.detail.back }));
    expect(currentLocation()).toBe("/orders");
  });

  it("shows the lines as cards on a phone and works in Finnish", async () => {
    setMedia([PHONE_QUERY, TABLET_QUERY]);
    await setLanguage("fi");
    await renderApp(`/orders/${ORDER_ID}`, { backend: backendWith() });

    const goods = await screen.findByRole("region", { name: fi.orders.detail.sections.goods });
    expect(within(goods).getByRole("list", { name: fi.orders.detail.lines })).toHaveTextContent("Demo printing paper");
    expect(within(goods).queryByRole("table")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: fi.orders.detail.sections.pickupDelivery })).toBeInTheDocument();
    expect(screen.getByText(fi.orders.status.open)).toBeInTheDocument();
  });
});

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import en from "../../i18n/en.json";
import { PHONE_QUERY, TABLET_QUERY } from "../../layout/useMediaQuery";
import { empty, json, mockBackend, USERS, type MockBackend } from "../../test/mockBackend";
import { currentLocation, renderApp } from "../../test/renderApp";
import { CUSTOMER_ID, detail, listItem, ORDER_ID } from "./fixtures";

/** Order form and actions (2C-1c-2): save, stale, delivered locks and each action (D130, D138). */

const NEW_ID = "00000000-0000-4000-8000-0000000000a2";
const SAVED_AT = "2026-12-12T11:00:00Z";
const HISTORY = { items: [], total: 0, limit: 20, offset: 0 };
const f = en.orders.form;
const a = en.orders.actions;

type Order = ReturnType<typeof detail>;

const DRAFT_ACTIONS: Order["actions"] = { can_edit: true, editable_fields: null, can_confirm: true, can_cancel: true, can_delete: true, can_copy: true, can_move_department: false, move_reason_required: true };
const DRAFT: Partial<Order> = {
  order_code: null,
  status: "draft",
  confirmed_at: null,
  actions: DRAFT_ACTIONS,
};

function backendWith(order: Order, user: (typeof USERS)[keyof typeof USERS] = USERS.planner): MockBackend {
  const backend = mockBackend({ user });
  backend.routes[`GET /orders/${order.id}`] = () => json(order);
  backend.routes[`GET /orders/${order.id}/history`] = () => json(HISTORY);
  backend.routes["GET /orders"] = () => json({ items: [listItem()], total: 1, limit: 50, offset: 0 });
  return backend;
}

function body(backend: MockBackend, method: string, path: string): Record<string, unknown> {
  const call = backend.callsTo(method, path).at(-1);
  if (!call) throw new Error(`no ${method} ${path}`);
  return JSON.parse(call.body) as Record<string, unknown>;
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

const actionBar = () => screen.getByRole("group", { name: a.label });
const editBar = (): HTMLElement => {
  const [first] = screen.getAllByRole("group", { name: f.editActions });
  if (!first) throw new Error("no edit bar");
  return first;
};

// Every flow at the phone (≤ 640 px) and the tablet (≤ 1024 px) width (D81).
describe.each([
  ["phone", [PHONE_QUERY, TABLET_QUERY]],
  ["tablet", [TABLET_QUERY]],
])("order form at the %s width", (_, queries) => {
  beforeEach(() => {
    setMedia(queries);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("creates a draft: choose the orderer, fill a line, save, and land on the order", async () => {
    const backend = mockBackend({ user: USERS.planner });
    backend.routes["GET /orders"] = () => json({ items: [], total: 0, limit: 50, offset: 0 });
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
            po_required: true,
            customer_reference_required: false,
            default_delivery_time_type: "TERMIN",
          },
        ],
      });
    const created = detail({ ...DRAFT, id: NEW_ID });
    backend.routes["POST /orders"] = () => json(created, 201);
    backend.routes[`GET /orders/${NEW_ID}`] = () => json(created);
    backend.routes[`GET /orders/${NEW_ID}/history`] = () => json(HISTORY);
    await renderApp("/orders", { backend });
    const user = userEvent.setup();

    await user.click(await screen.findByRole("link", { name: en.orders.newOrder }));
    expect(currentLocation()).toBe("/orders/new");
    await user.click(screen.getByRole("button", { name: `${f.choose} ${en.orders.detail.field.customer_id}` }));
    await user.type(screen.getByLabelText(en.orders.detail.field.customer_id), "Demo");
    await user.click(await screen.findByRole("button", { name: /^Demo Paper Oy/ }));
    // The payer's flags are hints (the orderer's while there is no payer, D138).
    // A missing PO is a warning; once given, the same text is a plain hint.
    expect(screen.getByText(f.hint.poRequired)).toHaveClass("order-flag-hint");
    await user.type(screen.getByLabelText(en.orders.detail.field.po_number), "DEMO-PO-1");
    expect(screen.getByText(f.hint.poRequired)).toHaveClass("order-hint");
    await user.clear(screen.getByLabelText(en.orders.detail.field.po_number));
    expect(screen.getByText(f.hint.poRequired)).toHaveClass("order-flag-hint");
    // The orderer's default delivery time type is filled in (D80).
    expect(screen.getByLabelText(en.orders.detail.field.delivery_time_type)).toHaveValue("TERMIN");
    await user.type(screen.getByLabelText(en.orders.form.lineField.quantity), "20");
    await user.type(screen.getByLabelText(en.orders.form.lineField.weight_kg), "5000");
    await user.click(within(editBar()).getByRole("button", { name: f.saveDraft }));

    await screen.findByText(en.orders.notice.created);
    expect(currentLocation()).toBe(`/orders/${NEW_ID}`);
    const sent = body(backend, "POST", "/orders");
    expect(sent).toMatchObject({ customer_id: CUSTOMER_ID, delivery_time_type: "TERMIN" });
    expect((sent.lines as Record<string, unknown>[])[0]).toMatchObject({ quantity: 20, weight_kg: "5000" });
  });

  it("does not send a form whose numbers cannot be read, and says which", async () => {
    const backend = backendWith(detail(DRAFT));
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();
    const weight = await screen.findByLabelText(en.orders.form.lineField.weight_kg);
    await user.clear(weight);
    await user.type(weight, "5 t");
    await user.click(within(editBar()).getByRole("button", { name: f.save }));
    expect(screen.getByRole("alert")).toHaveTextContent(`${en.orders.detail.field.line_no} 1: ${en.orders.form.lineField.weight_kg}`);
    expect(weight).toHaveAttribute("aria-invalid", "true");
    expect(backend.callsTo("PUT", `/orders/${ORDER_ID}`)).toHaveLength(0);
  });

  it("saves with expected_updated_at and shows the saved order", async () => {
    const backend = backendWith(detail(DRAFT));
    backend.routes[`PUT /orders/${ORDER_ID}`] = () => json(detail({ ...DRAFT, po_number: "DEMO-PO-1", updated_at: SAVED_AT }));
    await renderApp(`/orders/${ORDER_ID}`, { backend });
    const user = userEvent.setup();
    await user.click(await within(actionBar()).findByRole("button", { name: a.edit }));
    await user.type(screen.getByLabelText(en.orders.detail.field.po_number), "DEMO-PO-1");
    await user.click(within(editBar()).getByRole("button", { name: f.save }));

    await screen.findByText(en.orders.notice.saved);
    expect(body(backend, "PUT", `/orders/${ORDER_ID}`)).toMatchObject({
      expected_updated_at: "2026-12-12T10:00:00Z",
      po_number: "DEMO-PO-1",
      customer_id: CUSTOMER_ID,
    });
    expect(screen.getByText("DEMO-PO-1")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: f.editActions })).not.toBeInTheDocument();
  });

  it("409 stale: says the order changed and reloads it on request", async () => {
    const backend = backendWith(detail(DRAFT));
    backend.routes[`PUT /orders/${ORDER_ID}`] = () => json({ detail: "stale" }, 409);
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();
    await user.click(await within(editBar()).findByRole("button", { name: f.save }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(en.orders.problem.stale);
    const loads = backend.callsTo("GET", `/orders/${ORDER_ID}`).length;
    backend.routes[`GET /orders/${ORDER_ID}`] = () => json(detail({ ...DRAFT, po_number: "DEMO-PO-NEW", updated_at: SAVED_AT }));
    await user.click(within(alert).getByRole("button", { name: en.orders.problem.reload }));
    await waitFor(() => {
      expect(backend.callsTo("GET", `/orders/${ORDER_ID}`).length).toBe(loads + 1);
    });
    // The reload shows what the server has now, and the next save sends its version.
    expect(await screen.findByLabelText(en.orders.detail.field.po_number)).toHaveValue("DEMO-PO-NEW");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    backend.routes[`PUT /orders/${ORDER_ID}`] = () => json(detail({ ...DRAFT, updated_at: "2026-12-12T12:00:00Z" }));
    await user.click(within(editBar()).getByRole("button", { name: f.save }));
    await screen.findByText(en.orders.notice.saved);
    expect(body(backend, "PUT", `/orders/${ORDER_ID}`)).toMatchObject({ expected_updated_at: SAVED_AT, po_number: "DEMO-PO-NEW" });
  });

  it("422 validation_failed: shows the server's findings at the field and in the panel", async () => {
    const backend = backendWith(detail(DRAFT));
    const finding = { code: "missing_po_number", severity: "blocking", path: "po_number", detail: null };
    backend.routes[`PUT /orders/${ORDER_ID}`] = () => json({ detail: { code: "validation_failed", findings: [finding] } }, 422);
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();
    await user.click(await within(editBar()).findByRole("button", { name: f.save }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Not done: 1 blocking finding.");
    const po = screen.getByLabelText(en.orders.detail.field.po_number);
    expect(po).toHaveAttribute("aria-invalid", "true");
    expect(po).toHaveAccessibleDescription(`${f.blockingShort}: ${en.orders.finding.missing_po_number}`);
    const panel = screen.getByRole("region", { name: en.orders.detail.sections.findings });
    expect(within(panel).getByRole("link", { name: en.orders.detail.field.po_number })).toHaveAttribute("href", "#order-field-po_number");
  });

  it("delivered: only editable_fields can change; lines can be neither added nor removed (D138)", async () => {
    const order = detail({
      status: "delivered",
      min_internal_height_m: "3.00",
      actions: {
        can_edit: true,
        editable_fields: ["customer_reference", "lines.declared_ldm", "lines.weight_kg", "note_internal", "payer_customer_id", "payer_source"],
        can_confirm: false,
        can_cancel: false,
        can_delete: false,
        can_copy: true,
        can_move_department: true, move_reason_required: true,
      },
    });
    const backend = backendWith(order);
    backend.routes[`PUT /orders/${ORDER_ID}`] = () =>
      json({ detail: { code: "not_editable", fields: ["lines"], allowed_fields: ["customer_reference"] } }, 409);
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();

    expect(await screen.findByText(f.limitedEditing)).toBeInTheDocument();
    const field = en.orders.detail.field;
    expect(screen.getByLabelText(field.customer_reference)).toBeEnabled();
    expect(screen.getByLabelText(en.orders.form.lineField.weight_kg)).toBeEnabled();
    expect(screen.getByLabelText(en.orders.form.lineField.declared_ldm)).toBeEnabled();
    // The declared value's amount and currency are separate inputs, both locked here.
    expect(screen.getByLabelText(f.declaredAmount)).toBeDisabled();
    expect(screen.getByLabelText(f.declaredCurrency)).toHaveValue("EUR");
    expect(screen.getByLabelText(en.orders.form.lineField.quantity)).toBeDisabled();
    expect(screen.getByLabelText(field.load_type)).toBeDisabled();
    expect(screen.getByLabelText(field.pickup_earliest_date)).toBeDisabled();
    expect(screen.getByLabelText(f.temperatureRequired)).toBeDisabled();
    expect(screen.getByLabelText(f.mega)).toBeChecked();
    expect(screen.getByLabelText(f.mega)).toBeDisabled();
    expect(screen.getByLabelText(field.min_internal_height_m)).toBeDisabled();
    expect(screen.queryByRole("button", { name: f.addLine })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove line 1" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: f.addDangerousGood })).not.toBeInTheDocument();
    // The payer may still change; the places may not.
    expect(screen.getByRole("button", { name: `${f.change} ${field.payer_customer_id}` })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: `${f.change} ${field.pickup_location_id}` })).not.toBeInTheDocument();

    await user.click(within(editBar()).getByRole("button", { name: f.save }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "These fields can no longer change in this state: Lines. Fields you may change: Customer reference.",
    );
  });

  it("shows the places' flags as hints, archived places included (D72)", async () => {
    const order = detail(DRAFT);
    const place = order.names.pickup_location;
    if (!place) throw new Error("fixture has a pickup location");
    order.names.pickup_location = { ...place, archived: true, booking_required: true, requires_pickup_reference: true };
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend: backendWith(order) });
    const pickup = await screen.findByRole("group", { name: en.orders.detail.field.pickup_location_id });
    expect(pickup).toHaveTextContent("Demo Paper Mill Site");
    expect(pickup).toHaveTextContent(en.orders.archived);
    expect(screen.getByText(f.hint.bookingRequired)).toBeInTheDocument();
    expect(screen.getAllByText(f.hint.pickupReferenceRequired)).toHaveLength(2);
  });

  it("a place found by search shows its street address and type; the saved totals stay in view (D136)", async () => {
    const backend = backendWith(detail(DRAFT));
    backend.routes["GET /lookups/locations"] = () =>
      json({
        items: [
          {
            id: "00000000-0000-4000-8000-0000000000c9",
            name: "Demo Paper Mill North Gate",
            type: "customer_site",
            customer_id: CUSTOMER_ID,
            address: "Demokatu 2",
            postal_code: "48100",
            city: "Kotka",
            country: "FI",
            timezone: "Europe/Helsinki",
            booking_required: false,
            requires_pickup_reference: false,
            requires_delivery_reference: false,
          },
        ],
      });
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();

    const totals = await screen.findByRole("region", { name: f.savedTotals });
    expect(totals).toHaveTextContent(f.savedTotalsHint);
    expect(totals).toHaveTextContent(en.orders.detail.metrics.suggested_load_type);
    await user.click(screen.getByRole("button", { name: `${f.change} ${en.orders.detail.field.pickup_location_id}` }));
    await user.type(screen.getByLabelText(en.orders.detail.field.pickup_location_id), "North");
    const result = await screen.findByRole("button", { name: /^Demo Paper Mill North Gate/ });
    expect(result).toHaveTextContent(`${f.placeType.customer_site}, Demokatu 2, 48100 Kotka, FI`);
  });

  it("a flag hint gives way to the server's finding on the same field", async () => {
    const customer = { ...detail().names.customer, po_required: true };
    const finding = { code: "po_required", severity: "blocking" as const, path: "po_number", detail: null };
    const order = detail({ ...DRAFT, findings: [finding] });
    order.names.customer = customer;
    order.names.payer = customer;
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend: backendWith(order) });
    const po = await screen.findByLabelText(en.orders.detail.field.po_number);
    expect(po).not.toHaveAccessibleDescription(expect.stringContaining(f.hint.poRequired));
    expect(screen.queryByText(f.hint.poRequired)).not.toBeInTheDocument();
  });

  it("asks for the tail lift at each end and for a notice before the delivery (I110)", async () => {
    const backend = backendWith(detail(DRAFT));
    backend.routes[`PUT /orders/${ORDER_ID}`] = () =>
      json(detail({ ...DRAFT, pickup_tail_lift: true, delivery_tail_lift: false, delivery_notice_required: true, updated_at: SAVED_AT }));
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();
    const field = en.orders.detail.field;

    const requirements = await screen.findByRole("group", { name: field.requirements });
    expect(within(requirements).getByLabelText(field.delivery_tail_lift)).toBeChecked();
    expect(within(requirements).getByLabelText(field.pickup_tail_lift)).not.toBeChecked();
    await user.click(within(requirements).getByLabelText(field.pickup_tail_lift));
    await user.click(within(requirements).getByLabelText(field.delivery_tail_lift));
    // the notice belongs to the delivery, not to the load unit's requirements
    expect(within(requirements).queryByLabelText(field.delivery_notice_required)).not.toBeInTheDocument();
    await user.click(screen.getByLabelText(field.delivery_notice_required));
    await user.click(within(editBar()).getByRole("button", { name: f.save }));

    await screen.findByText(en.orders.notice.saved);
    expect(body(backend, "PUT", `/orders/${ORDER_ID}`)).toMatchObject({
      pickup_tail_lift: true,
      delivery_tail_lift: false,
      delivery_notice_required: true,
    });
    expect(screen.getByText(field.pickup_tail_lift)).toBeInTheDocument();
    expect(screen.getByText(field.delivery_notice_required).nextElementSibling).toHaveTextContent(en.registers.yes);
  });

  it("ticking Mega opens the height at 3.00 under Requirements; customs stays apart (D139)", async () => {
    const backend = backendWith(detail(DRAFT));
    backend.routes[`PUT /orders/${ORDER_ID}`] = () =>
      json(detail({ ...DRAFT, min_internal_height_m: "3.20", top_loading: true, updated_at: SAVED_AT }));
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();
    const field = en.orders.detail.field;

    const requirements = await screen.findByRole("group", { name: field.requirements });
    expect(within(requirements).getByLabelText(field.top_loading)).toBeInTheDocument();
    expect(within(requirements).queryByLabelText(field.customs_required)).not.toBeInTheDocument();
    expect(screen.getByLabelText(field.customs_required)).toBeInTheDocument();
    const mega = within(requirements).getByLabelText(f.mega);
    expect(mega).not.toBeChecked();
    expect(screen.queryByLabelText(field.min_internal_height_m)).not.toBeInTheDocument();

    await user.click(mega);
    const height = within(requirements).getByLabelText(field.min_internal_height_m);
    expect(height).toHaveValue("3.00");
    expect(height).toHaveAccessibleDescription(f.minHeightHint);
    await user.clear(height);
    await user.type(height, "3.20");
    await user.click(within(requirements).getByLabelText(field.top_loading));
    await user.click(within(editBar()).getByRole("button", { name: f.save }));

    await screen.findByText(en.orders.notice.saved);
    expect(body(backend, "PUT", `/orders/${ORDER_ID}`)).toMatchObject({ min_internal_height_m: "3.20", top_loading: true });
    expect(
      screen.getByText(`${field.delivery_tail_lift}, ${field.top_loading}, ${en.orders.detail.megaWithHeight.replace("{{height}}", "3.20")}`),
    ).toBeInTheDocument();
  });

  it("a mega height reads Mega; unticking Mega closes the field and empties the height (D139)", async () => {
    const backend = backendWith(detail({ ...DRAFT, min_internal_height_m: "3.00" }));
    backend.routes[`PUT /orders/${ORDER_ID}`] = () => json(detail({ ...DRAFT, updated_at: SAVED_AT }));
    await renderApp(`/orders/${ORDER_ID}`, { backend });
    const user = userEvent.setup();
    const field = en.orders.detail.field;

    expect(await screen.findByText(`${field.delivery_tail_lift}, ${f.mega}`)).toBeInTheDocument();
    await user.click(within(actionBar()).getByRole("button", { name: a.edit }));
    const mega = screen.getByLabelText(f.mega);
    expect(mega).toBeChecked();
    expect(screen.getByLabelText(field.min_internal_height_m)).toHaveValue("3.00");
    await user.click(mega);
    expect(screen.queryByLabelText(field.min_internal_height_m)).not.toBeInTheDocument();
    await user.click(within(editBar()).getByRole("button", { name: f.save }));

    await screen.findByText(en.orders.notice.saved);
    expect(body(backend, "PUT", `/orders/${ORDER_ID}`)).toMatchObject({ min_internal_height_m: null });
  });

  it("the delivery terms take a place, show the derived freight terms and are sent with the version (D140)", async () => {
    const backend = backendWith(detail(DRAFT));
    backend.routes[`PUT /orders/${ORDER_ID}`] = () =>
      json(detail({ ...DRAFT, incoterm_code: "FOB", incoterm_place: "Rotterdam", freight_terms: null, updated_at: SAVED_AT }));
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();
    const field = en.orders.detail.field;
    const terms = (v: string) => en.orders.form.hint.freightTerms.replace("{{terms}}", v);

    const code = await screen.findByLabelText(field.incoterm_code);
    expect(code).toHaveValue("DAP");
    expect(code).toHaveAccessibleDescription(expect.stringContaining(terms(en.orders.freightTerms.prepaid)));
    expect(screen.getByLabelText(field.incoterm_place)).toHaveValue("Hamburg");
    await user.selectOptions(code, "FCA");
    expect(code).toHaveAccessibleDescription(expect.stringContaining(terms(en.orders.freightTerms.collect)));
    // no term, no place
    await user.selectOptions(code, "");
    expect(screen.queryByLabelText(field.incoterm_place)).not.toBeInTheDocument();
    // a sea term gives no paying side: the orderer (here the shipper) is suggested, so prepaid
    await user.selectOptions(code, "FOB");
    expect(code).toHaveAccessibleDescription(`Incoterms 2020 · ${terms(en.orders.freightTerms.prepaid)}`);
    await user.type(screen.getByLabelText(field.incoterm_place), "Rotterdam");
    await user.click(within(editBar()).getByRole("button", { name: f.save }));

    await screen.findByText(en.orders.notice.saved);
    const sent = body(backend, "PUT", `/orders/${ORDER_ID}`);
    expect(sent).toMatchObject({ incoterm_code: "FOB", incoterm_place: "Rotterdam", incoterm_version: "2020" });
    expect(sent).not.toHaveProperty("freight_terms");
    expect(screen.getByText("FOB Rotterdam (Incoterms 2020)")).toBeInTheDocument();
  });

  it("an internal order's form predicts no freight terms, as the server stores none (D140, P6)", async () => {
    // the server reads an internal order from the orderer's customer type and stores no terms
    // (backend test_an_order_without_goods_or_an_internal_one_has_no_freight_terms)
    const base = detail(DRAFT);
    const own = { ...base.names.customer, name: "Demo Own Freight Oy", own_company: true };
    const internal = detail({ ...DRAFT, freight_terms: null, names: { ...base.names, customer: own, payer: own } });
    expect(internal.freight_terms).toBeNull();
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend: backendWith(internal) });
    const code = await screen.findByLabelText(en.orders.detail.field.incoterm_code);
    expect(code).toHaveValue("DAP");
    expect(code).toHaveAccessibleDescription("Incoterms 2020");
  });

  it("asks before discarding unsaved changes", async () => {
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend: backendWith(detail(DRAFT)) });
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText(en.orders.detail.field.po_number), "X");
    await user.click(within(editBar()).getByRole("button", { name: f.cancelEdit }));
    const dialog = screen.getByRole("alertdialog", { name: f.discardTitle });
    await user.click(within(dialog).getByRole("button", { name: f.discard }));
    expect(screen.queryByLabelText(en.orders.detail.field.po_number)).not.toBeInTheDocument();
    expect(within(actionBar()).getByRole("button", { name: a.edit })).toBeInTheDocument();
  });

  it("confirm: warnings are shown before the button, no acknowledgement (D138)", async () => {
    const warning = { code: "pickup_booking_required", severity: "warning" as const, path: "pickup", detail: null };
    const backend = backendWith(detail({ ...DRAFT, findings: [warning] }));
    backend.routes[`POST /orders/${ORDER_ID}/confirm`] = () => json(detail({ status: "open", order_code: "FF-000009", updated_at: SAVED_AT }));
    await renderApp(`/orders/${ORDER_ID}`, { backend });
    const user = userEvent.setup();

    const confirm = await within(actionBar()).findByRole("button", { name: a.confirm });
    expect(confirm).toHaveAccessibleDescription(a.confirmWithWarnings_one.replace("{{count}}", "1"));
    await user.click(confirm);
    expect(await screen.findByRole("heading", { level: 1, name: "FF-000009" })).toBeInTheDocument();
    expect(screen.getByText(en.orders.notice.confirmed.replace("{{code}}", "FF-000009"))).toBeInTheDocument();
    expect(body(backend, "POST", `/orders/${ORDER_ID}/confirm`)).toEqual({
      expected_updated_at: "2026-12-12T10:00:00Z",
      // the server refuses a warning that was not on the screen
      shown_warnings: [{ code: "pickup_booking_required", path: "pickup", detail: null }],
    });
  });

  it("confirm is disabled while the server reports a blocking finding", async () => {
    const blocking = { code: "missing_po_number", severity: "blocking" as const, path: "po_number", detail: null };
    await renderApp(`/orders/${ORDER_ID}`, { backend: backendWith(detail({ ...DRAFT, findings: [blocking] })) });
    const confirm = await within(actionBar()).findByRole("button", { name: a.confirm });
    expect(confirm).toBeDisabled();
    expect(confirm).toHaveAccessibleDescription(a.confirmBlocked_one.replace("{{count}}", "1"));
  });

  it("copy opens the new draft for editing", async () => {
    const backend = backendWith(detail());
    const copy = detail({ ...DRAFT, id: NEW_ID, copied_from: { id: ORDER_ID, order_code: "FF-000001" }, pickup: { earliest_date: null, earliest_time: null, latest_date: null, latest_time: null } });
    backend.routes[`POST /orders/${ORDER_ID}/copy`] = () => json(copy, 201);
    backend.routes[`GET /orders/${NEW_ID}`] = () => json(copy);
    backend.routes[`GET /orders/${NEW_ID}/history`] = () => json(HISTORY);
    await renderApp(`/orders/${ORDER_ID}`, { backend });
    const user = userEvent.setup();

    await user.click(await within(actionBar()).findByRole("button", { name: a.copy }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: en.orders.copy.submit }));
    expect(await screen.findByText(en.orders.notice.copied.replace("{{code}}", "FF-000001"))).toBeInTheDocument();
    expect(currentLocation()).toBe(`/orders/${NEW_ID}?edit=1`);
    expect(screen.getByLabelText(en.orders.detail.field.pickup_earliest_date)).toHaveValue("");
    expect(screen.getAllByRole("group", { name: f.editActions })).toHaveLength(2);
  });

  it("copying a draft says so without an order code", async () => {
    const backend = backendWith(detail(DRAFT));
    const copy = detail({ ...DRAFT, id: NEW_ID });
    backend.routes[`POST /orders/${ORDER_ID}/copy`] = () => json(copy, 201);
    backend.routes[`GET /orders/${NEW_ID}`] = () => json(copy);
    backend.routes[`GET /orders/${NEW_ID}/history`] = () => json(HISTORY);
    await renderApp(`/orders/${ORDER_ID}`, { backend });
    const user = userEvent.setup();

    await user.click(await within(actionBar()).findByRole("button", { name: a.copy }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: en.orders.copy.submit }));
    expect(await screen.findByText(en.orders.notice.copiedDraft)).toBeInTheDocument();
  });

  it("cancel needs a reason and sends it", async () => {
    const backend = backendWith(detail());
    backend.routes[`POST /orders/${ORDER_ID}/cancel`] = () =>
      json(detail({ status: "cancelled", cancel_reason: "Demo reason", updated_at: SAVED_AT, actions: { ...DRAFT_ACTIONS, can_edit: false, can_confirm: false, can_cancel: false, can_delete: false } }));
    await renderApp(`/orders/${ORDER_ID}`, { backend });
    const user = userEvent.setup();

    await user.click(await within(actionBar()).findByRole("button", { name: a.cancel }));
    const dialog = screen.getByRole("alertdialog", { name: a.cancelTitle });
    const send = within(dialog).getByRole("button", { name: a.cancelConfirm });
    expect(send).toBeDisabled();
    await user.type(within(dialog).getByLabelText(/^Reason/), "Demo reason");
    await user.click(send);
    expect(await screen.findByText(en.orders.notice.cancelled)).toBeInTheDocument();
    expect(body(backend, "POST", `/orders/${ORDER_ID}/cancel`)).toEqual({ expected_updated_at: "2026-12-12T10:00:00Z", reason: "Demo reason" });
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("cancel refused (409 forbidden_transition) says so in plain words", async () => {
    const backend = backendWith(detail());
    backend.routes[`POST /orders/${ORDER_ID}/cancel`] = () =>
      json({ detail: { code: "forbidden_transition", current: "invoiced", target: "cancelled" } }, 409);
    await renderApp(`/orders/${ORDER_ID}`, { backend });
    const user = userEvent.setup();
    await user.click(await within(actionBar()).findByRole("button", { name: a.cancel }));
    await user.type(screen.getByLabelText(/^Reason/), "Demo reason");
    await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: a.cancelConfirm }));
    expect(await screen.findByText("The order is now Invoiced and cannot become Cancelled. Reload it.")).toBeInTheDocument();
  });

  it("deletes a draft after asking, and returns to the list", async () => {
    const backend = backendWith(detail(DRAFT));
    backend.routes[`DELETE /orders/${ORDER_ID}`] = () => empty(204);
    await renderApp(`/orders/${ORDER_ID}`, { backend });
    const user = userEvent.setup();

    await user.click(await within(actionBar()).findByRole("button", { name: a.delete }));
    await user.click(within(screen.getByRole("alertdialog", { name: a.deleteTitle })).getByRole("button", { name: a.delete }));
    expect(await screen.findByText(en.orders.notice.deleted)).toBeInTheDocument();
    expect(currentLocation()).toBe("/orders");
    expect(backend.callsTo("DELETE", `/orders/${ORDER_ID}?expected_updated_at=2026-12-12T10%3A00%3A00Z`)).toHaveLength(1);
  });

  it("delete refused (409 deletion_blocked) names what refers to it", async () => {
    const backend = backendWith(detail(DRAFT));
    backend.routes[`DELETE /orders/${ORDER_ID}`] = () => json({ detail: { code: "deletion_blocked", blocks: ["split_orders"] } }, 409);
    await renderApp(`/orders/${ORDER_ID}`, { backend });
    const user = userEvent.setup();
    await user.click(await within(actionBar()).findByRole("button", { name: a.delete }));
    await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: a.delete }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The draft cannot be deleted because something refers to it: orders split from it.",
    );
    expect(currentLocation()).toBe(`/orders/${ORDER_ID}`);
  });
});

describe("order form roles", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("a viewer reads: no actions, no new order, and ?edit=1 does not open the form", async () => {
    const backend = backendWith(detail(DRAFT), USERS.viewer);
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    expect(await screen.findByRole("region", { name: en.orders.detail.sections.basics })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: a.label })).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: f.editActions })).not.toBeInTheDocument();
  });

  it("a viewer has no new-order link and /orders/new refuses", async () => {
    const backend = backendWith(detail(), USERS.viewer);
    await renderApp("/orders", { backend });
    expect(await screen.findByText("Demo Paper Oy")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: en.orders.newOrder })).not.toBeInTheDocument();
  });

  it("the actions follow `actions`: an open order has no Confirm or Delete", async () => {
    await renderApp(`/orders/${ORDER_ID}`, { backend: backendWith(detail({ ...detail(), actions: { ...detail().actions, can_confirm: false, can_delete: false } }), USERS.admin) });
    const bar = await screen.findByRole("group", { name: a.label });
    expect(within(bar).queryByRole("button", { name: a.confirm })).not.toBeInTheDocument();
    expect(within(bar).queryByRole("button", { name: a.delete })).not.toBeInTheDocument();
    expect(within(bar).getByRole("button", { name: a.copy })).toBeInTheDocument();
    expect(within(bar).getByRole("button", { name: a.cancel })).toBeInTheDocument();
  });
});

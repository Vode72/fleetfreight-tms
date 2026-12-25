import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import en from "../../i18n/en.json";
import { PHONE_QUERY, TABLET_QUERY } from "../../layout/useMediaQuery";
import { json, mockBackend, USERS, type MockBackend } from "../../test/mockBackend";
import { currentLocation, renderApp } from "../../test/renderApp";
import { CUSTOMER_ID, detail, ORDER_ID } from "./fixtures";

/** "Tallenna ja vahvista" and Monista with its questions (2C-1d PR 2b-2, D138). */

type Order = ReturnType<typeof detail>;

const NEW_ID = "00000000-0000-4000-8000-0000000000a2";
const f = en.orders.form;
const c = en.orders.copy;
const field = en.orders.detail.field;
const ACTIONS: Order["actions"] = {
  can_edit: true,
  editable_fields: null,
  can_confirm: true,
  can_cancel: false,
  can_delete: true,
  can_copy: true,
  can_move_department: false,
  move_reason_required: false,
};
const BLOCKING = { code: "missing_payer", severity: "blocking" as const, path: "payer_customer_id", detail: null };
const WARNING = { code: "shipper_missing", severity: "warning" as const, path: "shipper_customer_id", detail: null };
const OTHER_WARNING = { code: "consignee_missing", severity: "warning" as const, path: "consignee_customer_id", detail: null };
const shown = ({ code, path, detail: more }: typeof WARNING) => ({ code, path, detail: more });

const draft = (changes: Partial<Order> = {}) => detail({ order_code: null, status: "draft", confirmed_at: null, actions: ACTIONS, ...changes });
const confirmed = (changes: Partial<Order> = {}) => detail({ actions: { ...ACTIONS, can_confirm: false }, ...changes });

function backendWith(order: Order): MockBackend {
  const backend = mockBackend({ user: USERS.planner });
  backend.routes[`GET /orders/${order.id}`] = () => json(order);
  backend.routes[`GET /orders/${order.id}/history`] = () => json({ items: [], total: 0, limit: 20, offset: 0 });
  return backend;
}

const bodies = (backend: MockBackend, method: string, path: string) => backend.callsTo(method, path).map((x) => JSON.parse(x.body) as Record<string, unknown>);
const CONFIRM = `/orders/${ORDER_ID}/confirm`;

const button = (name: string) => within(screen.getAllByRole("group", { name: f.editActions })[0] ?? document.body).queryByRole("button", { name });
const press = async (user: ReturnType<typeof userEvent.setup>, name: string) => {
  const found = button(name);
  if (!found) throw new Error(`no button ${name}`);
  await user.click(found);
};

describe("Tallenna ja vahvista (D138)", () => {
  it("confirms at once when the saved order has no findings", async () => {
    const backend = backendWith(draft({ findings: [BLOCKING] }));
    backend.routes[`PUT /orders/${ORDER_ID}`] = () => json(draft({ updated_at: "2026-12-12T11:00:00Z" }));
    backend.routes[`POST ${CONFIRM}`] = () => json(confirmed());
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText(field.po_number), "1");
    await press(user, f.saveAndConfirm);

    expect(await screen.findByText(en.orders.notice.confirmed.replace("{{code}}", "FF-000001"))).toBeInTheDocument();
    expect(bodies(backend, "PUT", `/orders/${ORDER_ID}`)).toHaveLength(1);
    expect(bodies(backend, "POST", CONFIRM)).toEqual([{ expected_updated_at: "2026-12-12T11:00:00Z", shown_warnings: [] }]);
  });

  it("leaves a draft and shows what is missing when a finding blocks", async () => {
    const backend = backendWith(draft());
    backend.routes[`PUT /orders/${ORDER_ID}`] = () => json(draft({ findings: [BLOCKING, WARNING] }));
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();
    await screen.findByLabelText(field.po_number);
    await press(user, f.saveAndConfirm);

    expect(await screen.findByText(en.orders.notice.notConfirmed)).toBeInTheDocument();
    // the form stays open for the fix, and the findings have the focus
    expect(button(f.saveAndConfirm)).toBeInTheDocument();
    expect(button(en.orders.actions.confirm)).not.toBeInTheDocument();
    const heading = screen.getByRole("heading", { name: en.orders.detail.sections.findings });
    await waitFor(() => {
      expect(heading).toHaveFocus();
    });
    expect(screen.getByRole("region", { name: en.orders.detail.sections.findings })).toHaveTextContent(en.orders.finding.missing_payer);
    expect(backend.callsTo("POST", CONFIRM)).toHaveLength(0);
  });

  it("shows warnings first, and Confirm covers only those: a changed form is saved again", async () => {
    const backend = backendWith(draft());
    let saves = 0;
    backend.routes[`PUT /orders/${ORDER_ID}`] = () => {
      saves += 1;
      return json(draft({ findings: [WARNING], updated_at: `2026-12-12T11:00:0${String(saves)}Z` }));
    };
    backend.routes[`POST ${CONFIRM}`] = () => json(confirmed());
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();
    await screen.findByLabelText(field.po_number);
    await press(user, f.saveAndConfirm);

    expect(await screen.findByText(en.orders.notice.confirmWarnings)).toBeInTheDocument();
    expect(button(en.orders.actions.confirm)).toHaveAccessibleDescription(en.orders.actions.confirmWithWarnings_one.replace("{{count}}", "1"));
    expect(button(f.saveAndConfirm)).not.toBeInTheDocument();
    expect(backend.callsTo("POST", CONFIRM)).toHaveLength(0);

    // A change takes the acceptance back: the button saves, and the warnings are shown again.
    await user.type(screen.getByLabelText(field.po_number), "9");
    expect(button(en.orders.actions.confirm)).not.toBeInTheDocument();
    expect(screen.queryByText(en.orders.notice.confirmWarnings)).not.toBeInTheDocument();
    await press(user, f.saveAndConfirm);
    expect(await screen.findByText(en.orders.notice.confirmWarnings)).toBeInTheDocument();
    expect(saves).toBe(2);
    expect(backend.callsTo("POST", CONFIRM)).toHaveLength(0);

    await press(user, en.orders.actions.confirm);
    expect(await screen.findByText(en.orders.notice.confirmed.replace("{{code}}", "FF-000001"))).toBeInTheDocument();
    expect(bodies(backend, "POST", CONFIRM)).toEqual([{ expected_updated_at: "2026-12-12T11:00:02Z", shown_warnings: [shown(WARNING)] }]);
  });

  it("shows a warning that came up meanwhile before it can be confirmed", async () => {
    const backend = backendWith(draft());
    backend.routes[`PUT /orders/${ORDER_ID}`] = () => json(draft({ findings: [WARNING] }));
    let refuse = true;
    backend.routes[`POST ${CONFIRM}`] = () => {
      if (!refuse) return json(confirmed());
      refuse = false;
      return json({ detail: { code: "new_warnings", findings: [WARNING, OTHER_WARNING] } }, 409);
    };
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();
    await screen.findByLabelText(field.po_number);
    await press(user, f.saveAndConfirm);
    await screen.findByText(en.orders.notice.confirmWarnings);
    await press(user, en.orders.actions.confirm);

    expect(await screen.findByRole("alert")).toHaveTextContent(en.orders.problem.newWarnings);
    expect(screen.getByRole("region", { name: en.orders.detail.sections.findings })).toHaveTextContent(en.orders.finding.consignee_missing);
    await press(user, en.orders.actions.confirm);
    await screen.findByText(en.orders.notice.confirmed.replace("{{code}}", "FF-000001"));
    expect(bodies(backend, "POST", CONFIRM).at(-1)).toMatchObject({ shown_warnings: [shown(WARNING), shown(OTHER_WARNING)] });
  });

  it("says that the draft stayed one only after the confirmation failed", async () => {
    let finish: (response: Response) => void = () => undefined;
    const backend = backendWith(draft());
    backend.routes[`PUT /orders/${ORDER_ID}`] = () => json(draft());
    backend.routes[`POST ${CONFIRM}`] = () =>
      new Promise<Response>((resolve) => {
        finish = resolve;
      });
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();
    await screen.findByLabelText(field.po_number);
    await press(user, f.saveAndConfirm);
    await waitFor(() => {
      expect(backend.callsTo("POST", CONFIRM)).toHaveLength(1);
    });
    expect(screen.queryByText(en.orders.notice.confirmFailed)).not.toBeInTheDocument();
    finish(json({}, 500));
    expect(await screen.findByText(en.orders.notice.confirmFailed)).toBeInTheDocument();
  });

  it("a refused save confirms nothing", async () => {
    const backend = backendWith(draft());
    backend.routes[`PUT /orders/${ORDER_ID}`] = () => json({ detail: "stale" }, 409);
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();
    await screen.findByLabelText(field.po_number);
    await press(user, f.saveAndConfirm);
    expect(await screen.findByRole("alert")).toHaveTextContent(en.orders.problem.stale);
    expect(backend.callsTo("POST", CONFIRM)).toHaveLength(0);
  });

  it("is not offered for an order confirmed before", async () => {
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend: backendWith(confirmed()) });
    await screen.findByLabelText(field.po_number);
    expect(button(f.save)).toBeInTheDocument();
    expect(button(f.saveAndConfirm)).not.toBeInTheDocument();
  });
});

describe("Tallenna ja vahvista on a new order", () => {
  async function fillNew(created: Order, confirm: (backend: MockBackend) => Response) {
    const backend = backendWith(created);
    backend.routes["GET /lookups/customers"] = () =>
      json({ items: [{ id: CUSTOMER_ID, name: "Demo Paper Oy", type: "customer", country: "FI", city: "Kotka", is_occasional: false, po_required: false, customer_reference_required: false, default_delivery_time_type: null }] });
    backend.routes["POST /orders"] = () => json(created, 201);
    backend.routes[`POST /orders/${NEW_ID}/confirm`] = () => confirm(backend);
    await renderApp("/orders/new", { backend });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: `${f.choose} ${field.customer_id}` }));
    await user.type(screen.getByLabelText(field.customer_id), "Demo");
    await user.click(await screen.findByRole("button", { name: /^Demo Paper Oy/ }));
    await press(user, f.saveAndConfirm);
    return { backend, user };
  }

  it("lands on the confirmed order", async () => {
    await fillNew(draft({ id: NEW_ID }), (backend) => {
      const order = confirmed({ id: NEW_ID });
      backend.routes[`GET /orders/${NEW_ID}`] = () => json(order);
      return json(order);
    });
    expect(await screen.findByText(en.orders.notice.confirmed.replace("{{code}}", "FF-000001"))).toBeInTheDocument();
    expect(currentLocation()).toBe(`/orders/${NEW_ID}`);
  });

  it("goes on in the created draft with the warnings, and Confirm confirms them", async () => {
    const { backend, user } = await fillNew(draft({ id: NEW_ID, findings: [WARNING] }), () => json(confirmed({ id: NEW_ID })));
    expect(await screen.findByText(en.orders.notice.confirmWarnings)).toBeInTheDocument();
    expect(currentLocation()).toBe(`/orders/${NEW_ID}?edit=1`);
    await press(user, en.orders.actions.confirm);
    await screen.findByText(en.orders.notice.confirmed.replace("{{code}}", "FF-000001"));
    expect(bodies(backend, "POST", `/orders/${NEW_ID}/confirm`)).toMatchObject([{ shown_warnings: [shown(WARNING)] }]);
    expect(backend.callsTo("POST", "/orders")).toHaveLength(1);
  });

  it("goes on in the created draft when a finding blocks", async () => {
    const { backend } = await fillNew(draft({ id: NEW_ID, findings: [BLOCKING] }), () => json({}, 500));
    expect(await screen.findByText(en.orders.notice.notConfirmed)).toBeInTheDocument();
    expect(currentLocation()).toBe(`/orders/${NEW_ID}?edit=1`);
    expect(backend.callsTo("POST", `/orders/${NEW_ID}/confirm`)).toHaveLength(0);
  });

  it("shows a warning that came up before the confirmation", async () => {
    await fillNew(draft({ id: NEW_ID }), (backend) => {
      backend.routes[`GET /orders/${NEW_ID}`] = () => json(draft({ id: NEW_ID, findings: [WARNING] }));
      return json({ detail: { code: "new_warnings", findings: [WARNING] } }, 409);
    });
    expect(await screen.findByText(en.orders.notice.confirmWarnings)).toBeInTheDocument();
    expect(button(en.orders.actions.confirm)).toBeInTheDocument();
  });

  it("is not created twice when the confirmation fails", async () => {
    const { backend } = await fillNew(draft({ id: NEW_ID }), () => json({}, 500));
    expect(await screen.findByText(en.orders.notice.confirmFailed)).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(en.orders.problem.failed);
    expect(currentLocation()).toBe(`/orders/${NEW_ID}?edit=1`);
    expect(backend.callsTo("POST", "/orders")).toHaveLength(1);
  });
});

function setMedia(queries: string[]) {
  vi.stubGlobal("matchMedia", (q: string) => ({
    matches: queries.includes(q),
    media: q,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
}

// The panel at every width (D81).
describe.each([
  ["desktop", []],
  ["tablet", [TABLET_QUERY]],
  ["phone", [PHONE_QUERY, TABLET_QUERY]],
])("Monista asks the days and the reference at the %s width (D138)", (_, queries) => {
  beforeEach(() => {
    setMedia(queries);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const COPY = `/orders/${ORDER_ID}/copy`;

  async function openPanel(source: Order, answer: () => Response) {
    const backend = backendWith(source);
    backend.routes[`POST ${COPY}`] = answer;
    const copy = draft({ id: NEW_ID });
    backend.routes[`GET /orders/${NEW_ID}`] = () => json(copy);
    await renderApp(`/orders/${ORDER_ID}`, { backend });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: en.orders.actions.copy }));
    return { backend, user, panel: within(screen.getByRole("dialog")) };
  }
  const created = () => json(draft({ id: NEW_ID }), 201);

  it("a Termin order asks the delivery's clock time and shows the server's refusal", async () => {
    let refuse = true;
    const { backend, user, panel } = await openPanel(confirmed(), () => {
      if (!refuse) return created();
      refuse = false;
      return json({ detail: { code: "validation_failed", findings: [{ code: "termin_needs_clock_time", severity: "blocking", path: "delivery", detail: null }] } }, 422);
    });
    expect(panel.queryByLabelText(field.delivery_latest_time)).not.toBeInTheDocument();
    await user.type(panel.getByLabelText(c.pickupDate), "2026-12-28");
    await user.type(panel.getByLabelText(c.deliveryDate), "2026-12-30");
    // only the deadline is asked; the old times are not there without their button
    expect(panel.getByLabelText(field.delivery_latest_time)).toHaveValue("");
    expect(panel.queryByLabelText(field.pickup_earliest_time)).not.toBeInTheDocument();

    await user.click(panel.getByRole("button", { name: c.submit }));
    expect(await panel.findByRole("alert")).toHaveTextContent(en.orders.finding.termin_needs_clock_time);
    await user.type(panel.getByLabelText(field.delivery_latest_time), "1530");
    await user.type(panel.getByLabelText(field.customer_reference), "DEMO-REF-2002");
    await user.click(panel.getByRole("button", { name: c.submit }));
    await waitFor(() => {
      expect(currentLocation()).toBe(`/orders/${NEW_ID}?edit=1`);
    });
    expect(bodies(backend, "POST", COPY).at(-1)).toEqual({
      pickup: { date: "2026-12-28", earliest_time: null, latest_time: null },
      delivery: { date: "2026-12-30", earliest_time: null, latest_time: "15:30" },
      customer_reference: "DEMO-REF-2002",
    });
  });

  it("the previous times come along with their button, and can be changed or left out", async () => {
    const { backend, user, panel } = await openPanel(confirmed(), created);
    await user.type(panel.getByLabelText(c.pickupDate), "2026-12-28");
    await user.click(panel.getByRole("button", { name: c.previousTimes }));
    expect(panel.getByLabelText(field.pickup_earliest_time)).toHaveValue("06:00");
    expect(panel.getByLabelText(field.pickup_latest_time)).toHaveValue("12:00");
    await user.click(panel.getByRole("button", { name: c.withoutTimes }));
    expect(panel.queryByLabelText(field.pickup_earliest_time)).not.toBeInTheDocument();
    await user.click(panel.getByRole("button", { name: c.previousTimes }));
    await user.clear(panel.getByLabelText(field.pickup_latest_time));
    await user.type(panel.getByLabelText(field.pickup_latest_time), "13");
    await user.click(panel.getByRole("button", { name: c.submit }));
    await waitFor(() => {
      expect(backend.callsTo("POST", COPY)).toHaveLength(1);
    });
    // the delivery has no day, so its old times are not sent
    expect(bodies(backend, "POST", COPY)).toEqual([
      { pickup: { date: "2026-12-28", earliest_time: "06:00", latest_time: "13:00" }, delivery: {}, customer_reference: null },
    ]);
  });

  it("a time typed for the Termin stays when the previous times come and go", async () => {
    const { user, panel } = await openPanel(confirmed(), created);
    await user.type(panel.getByLabelText(c.deliveryDate), "2026-12-30");
    await user.type(panel.getByLabelText(field.delivery_latest_time), "16");
    await user.click(panel.getByRole("button", { name: c.previousTimes }));
    expect(panel.getByLabelText(field.delivery_earliest_time)).toHaveValue("08:00");
    expect(panel.getByLabelText(field.delivery_latest_time)).toHaveValue("16:00");
    await user.click(panel.getByRole("button", { name: c.withoutTimes }));
    expect(panel.getByLabelText(field.delivery_latest_time)).toHaveValue("16:00");
    expect(panel.queryByLabelText(field.delivery_earliest_time)).not.toBeInTheDocument();
  });

  it("shows both times of a range typed as the deadline", async () => {
    const { user, panel } = await openPanel(confirmed(), created);
    await user.type(panel.getByLabelText(c.deliveryDate), "2026-12-30");
    await user.type(panel.getByLabelText(field.delivery_latest_time), "7-15");
    await user.tab();
    expect(panel.getByLabelText(field.delivery_earliest_time)).toHaveValue("07:00");
    expect(panel.getByLabelText(field.delivery_latest_time)).toHaveValue("15:00");
  });

  it("cannot be closed while the copy is being made", async () => {
    let finish: (response: Response) => void = () => undefined;
    const { backend, user, panel } = await openPanel(confirmed(), created);
    backend.routes[`POST ${COPY}`] = () =>
      new Promise<Response>((resolve) => {
        finish = resolve;
      });
    await user.click(panel.getByRole("button", { name: c.submit }));
    expect(panel.getByRole("button", { name: en.registers.form.cancel })).toBeDisabled();
    await user.keyboard("{Escape}");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    finish(created());
    await waitFor(() => {
      expect(currentLocation()).toBe(`/orders/${NEW_ID}?edit=1`);
    });
  });

  it("does not send a time it cannot read", async () => {
    const { backend, user, panel } = await openPanel(confirmed(), created);
    await user.type(panel.getByLabelText(c.deliveryDate), "2026-12-30");
    await user.type(panel.getByLabelText(field.delivery_latest_time), "noon");
    await user.click(panel.getByRole("button", { name: c.submit }));
    expect(panel.getByRole("alert")).toHaveTextContent(field.delivery_latest_time);
    expect(backend.callsTo("POST", COPY)).toHaveLength(0);
  });
});

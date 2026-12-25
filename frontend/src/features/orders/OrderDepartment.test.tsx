import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import en from "../../i18n/en.json";
import fi from "../../i18n/fi.json";
import { setLanguage } from "../../i18n";
import { PHONE_QUERY, TABLET_QUERY } from "../../layout/useMediaQuery";
import { DEPARTMENTS, json, mockBackend, USERS, type MockBackend } from "../../test/mockBackend";
import { renderApp } from "../../test/renderApp";
import { CUSTOMER_ID, detail, ORDER_ID } from "./fixtures";

/** The department (D141), the paying company (D142) and the texts of D143 on the order page. */

type Order = ReturnType<typeof detail>;
const [THERMO, PRESSU] = DEPARTMENTS;
const f = en.orders.form;
const a = en.orders.actions;
const DEPARTMENT = en.orders.detail.field.department_id;
const EMPTY_HISTORY = { items: [], total: 0, limit: 20, offset: 0, names: {} };

function draft(overrides: Partial<Order> = {}): Order {
  const base = detail();
  return detail({
    order_code: null,
    status: "draft",
    confirmed_at: null,
    actions: { ...base.actions, can_confirm: true, can_delete: true, can_move_department: false, move_reason_required: true },
    ...overrides,
  });
}

/** An order that has no department. */
function without(order: Order): Order {
  return { ...order, actions: { ...order.actions, move_reason_required: false }, department_id: null, department_source: null, names: { ...order.names, department: null } };
}

function backendWith(order: Order): MockBackend {
  const backend = mockBackend({ user: USERS.planner });
  backend.routes[`GET /orders/${ORDER_ID}`] = () => json(order);
  backend.routes[`GET /orders/${ORDER_ID}/history`] = () => json(EMPTY_HISTORY);
  backend.routes[`PUT /orders/${ORDER_ID}`] = () => json(order);
  return backend;
}

function sent(backend: MockBackend, method: string, path: string): Record<string, unknown> {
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

const saveButton = () => {
  const [first] = screen.getAllByRole("button", { name: f.save });
  if (!first) throw new Error("no save button");
  return first;
};

describe.each([
  ["phone", [PHONE_QUERY, TABLET_QUERY]],
  ["tablet", [TABLET_QUERY]],
  ["desktop", []],
])("department at the %s width", (_, queries) => {
  beforeEach(() => {
    setMedia(queries);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("a department chosen by hand is sent as manual, and cleared for the suggestion", async () => {
    const backend = backendWith(draft());
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();
    const field = await screen.findByLabelText(DEPARTMENT);
    await waitFor(() => {
      expect(within(field).getByRole("option", { name: THERMO.name })).toBeInTheDocument();
    });
    expect(field).toHaveValue(PRESSU.id);
    expect(field).toHaveAccessibleDescription(f.departmentDerived);
    await user.selectOptions(field, THERMO.name);
    expect(field).toHaveAccessibleDescription(f.departmentManual);
    await user.click(saveButton());
    await screen.findByText(en.orders.notice.saved);
    expect(sent(backend, "PUT", `/orders/${ORDER_ID}`)).toMatchObject({ department_id: THERMO.id, department_source: "manual" });

    await user.click(screen.getByRole("button", { name: a.edit }));
    await user.selectOptions(await screen.findByLabelText(DEPARTMENT), f.departmentSuggest);
    await user.click(saveButton());
    await waitFor(() => {
      expect(sent(backend, "PUT", `/orders/${ORDER_ID}`)).toMatchObject({ department_id: null, department_source: null });
    });
  });

  it("says plainly that there are no departments", async () => {
    const backend = backendWith(
      without(draft({ findings: [{ code: "no_departments", severity: "blocking", path: "department_id", detail: null }] })),
    );
    backend.routes["GET /lookups/departments"] = () => json({ items: [] });
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    expect(await screen.findByText(en.departments.none)).toBeInTheDocument();
    const findings = screen.getByRole("region", { name: en.orders.detail.sections.findings });
    expect(findings).toHaveTextContent(en.orders.finding.no_departments);
  });

  it("moves a confirmed order with a reason; the form only shows the department", async () => {
    const order = detail();
    const backend = backendWith(order);
    backend.routes[`POST /orders/${ORDER_ID}/move-department`] = () =>
      json(
        detail({
          department_id: THERMO.id,
          department_source: "manual",
          names: { ...order.names, department: { ...THERMO, archived: false } },
          updated_at: "2026-12-12T11:00:00Z",
        }),
      );
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();
    expect(await screen.findByText(f.departmentLocked)).toBeInTheDocument();
    expect(screen.queryByLabelText(DEPARTMENT)).not.toBeInTheDocument();
    const [close] = screen.getAllByRole("button", { name: f.cancelEdit });
    if (close) await user.click(close);

    await user.click(screen.getByRole("button", { name: a.move }));
    const dialog = screen.getByRole("dialog", { name: a.move });
    const select = within(dialog).getByLabelText(new RegExp(`^${DEPARTMENT}`));
    await waitFor(() => {
      expect(within(select).getByRole("option", { name: THERMO.name })).toBeInTheDocument();
    });
    // the present department is not a choice
    expect(within(select).queryByRole("option", { name: PRESSU.name })).not.toBeInTheDocument();
    await user.selectOptions(select, THERMO.name);
    const confirm = within(dialog).getByRole("button", { name: a.moveConfirm });
    expect(confirm).toBeDisabled();
    await user.type(within(dialog).getByLabelText(new RegExp(`^${a.moveReason}`)), "Demo: chilled goods");
    await user.click(confirm);
    await screen.findByText(en.orders.notice.moved);
    expect(sent(backend, "POST", `/orders/${ORDER_ID}/move-department`)).toEqual({
      expected_updated_at: order.updated_at,
      department_id: THERMO.id,
      reason: "Demo: chilled goods",
    });
    expect(screen.getByRole("region", { name: en.orders.detail.sections.basics })).toHaveTextContent(THERMO.name);
  });

  it("the first department of a confirmed order needs no reason", async () => {
    const backend = backendWith(without(detail()));
    backend.routes[`POST /orders/${ORDER_ID}/move-department`] = () => json(detail());
    await renderApp(`/orders/${ORDER_ID}`, { backend });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: a.move }));
    const dialog = screen.getByRole("dialog", { name: a.move });
    expect(dialog).toHaveTextContent(a.moveFirstText);
    await within(dialog).findByRole("option", { name: PRESSU.name });
    await user.selectOptions(within(dialog).getByLabelText(new RegExp(`^${DEPARTMENT}`)), PRESSU.name);
    await user.click(within(dialog).getByRole("button", { name: a.moveConfirm }));
    await screen.findByText(en.orders.notice.moved);
    expect(sent(backend, "POST", `/orders/${ORDER_ID}/move-department`)).toMatchObject({ department_id: PRESSU.id, reason: null });
  });

  it("the own department is set in the user menu, not among the display settings", async () => {
    const backend = backendWith(detail());
    await renderApp(`/orders/${ORDER_ID}`, { backend });
    const user = userEvent.setup();
    await screen.findByRole("region", { name: en.orders.detail.sections.basics });
    if (queries.includes(PHONE_QUERY)) await user.click(screen.getByRole("button", { name: en.nav.openMenu }));
    expect(screen.queryByLabelText(en.departments.own)).not.toBeInTheDocument();
    const settings = screen.getByRole("button", { name: en.auth.user.settings });
    await user.click(settings);
    const own = screen.getByLabelText(en.departments.own);
    await within(own).findByRole("option", { name: THERMO.name });
    await user.selectOptions(own, THERMO.name);
    await screen.findByText(en.departments.saved);
    expect(sent(backend, "PATCH", "/auth/me/preferences")).toEqual({ department_id: THERMO.id });
    expect(own).toHaveValue(THERMO.id);
    // Escape closes it; opened again it shows the saved choice
    await user.keyboard("{Escape}");
    expect(screen.queryByLabelText(en.departments.own)).not.toBeInTheDocument();
    expect(settings).toHaveFocus();
    await user.click(settings);
    await waitFor(() => {
      expect(screen.getByLabelText(en.departments.own)).toHaveValue(THERMO.id);
    });
  });
});

describe("own department", () => {
  it("a refused save keeps the old choice and says so", async () => {
    const backend = backendWith(detail());
    backend.routes["PATCH /auth/me/preferences"] = () => json({ detail: "department_invalid" }, 422);
    await renderApp(`/orders/${ORDER_ID}`, { backend });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: en.auth.user.settings }));
    const own = screen.getByLabelText(en.departments.own);
    await within(own).findByRole("option", { name: THERMO.name });
    await user.selectOptions(own, THERMO.name);
    expect(await screen.findByText(en.departments.saveFailed)).toBeInTheDocument();
    expect(own).toHaveValue("");
  });
});

describe("order page texts of 2C-1d", () => {
  const COMPANY = { ...detail().names.payer, id: "00000000-0000-4000-8000-0000000000c9", name: "Demo Konserni Oy" } as NonNullable<Order["names"]["payer"]>;

  function invoicedToCompany(): Order {
    const base = detail();
    const suggestion = base.payer_suggestion;
    if (!suggestion) throw new Error("the fixture has a suggestion");
    return detail({
      payer_customer_id: COMPANY.id,
      payer_party_customer_id: CUSTOMER_ID,
      names: { ...base.names, payer: COMPANY, payer_party: base.names.customer },
      payer_suggestion: { ...suggestion, customer_id: COMPANY.id, customer_name: COMPANY.name, party_id: CUSTOMER_ID, party_name: "Demo Paper Oy" },
    });
  }

  it("names the paying company and the party it pays for (D142)", async () => {
    await renderApp(`/orders/${ORDER_ID}`, { backend: backendWith(invoicedToCompany()) });
    const panel = await screen.findByRole("region", { name: en.orders.detail.sections.findings });
    const text = "Demo Konserni Oy (pays for: Demo Paper Oy)";
    expect(panel).toHaveTextContent(`${en.orders.detail.payerSuggestion}: ${text}`);
    expect(screen.getByRole("region", { name: en.orders.detail.sections.basics })).toHaveTextContent(text);
  });

  it("shows the stored payer beside a suggestion a later customer card gives (D142)", async () => {
    const order = invoicedToCompany();
    const suggestion = order.payer_suggestion;
    if (!suggestion) throw new Error("the fixture has a suggestion");
    const changed = { ...order, payer_suggestion: { ...suggestion, customer_id: THERMO.id, customer_name: "Demo Uusi Konserni Oy" } };
    await renderApp(`/orders/${ORDER_ID}`, { backend: backendWith(changed) });
    const panel = await screen.findByRole("region", { name: en.orders.detail.sections.findings });
    expect(panel).toHaveTextContent("Payer: Demo Konserni Oy (pays for: Demo Paper Oy) (suggestion: Demo Uusi Konserni Oy");
  });

  it("a refused move keeps the panel and the reason, and says why", async () => {
    const backend = backendWith(detail());
    backend.routes[`POST /orders/${ORDER_ID}/move-department`] = () => json({ detail: { code: "stale" } }, 409);
    await renderApp(`/orders/${ORDER_ID}`, { backend });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: a.move }));
    const dialog = screen.getByRole("dialog", { name: a.move });
    await within(dialog).findByRole("option", { name: THERMO.name });
    await user.selectOptions(within(dialog).getByLabelText(new RegExp(`^${DEPARTMENT}`)), THERMO.name);
    const reason = within(dialog).getByLabelText(new RegExp(`^${a.moveReason}`));
    await user.type(reason, "Demo: chilled goods");
    await user.click(within(dialog).getByRole("button", { name: a.moveConfirm }));
    expect(await within(dialog).findByRole("alert")).toBeInTheDocument();
    expect(reason).toHaveValue("Demo: chilled goods");
  });

  it("says that there is no other department to move to", async () => {
    const backend = backendWith(detail());
    backend.routes["GET /lookups/departments"] = () => json({ items: [PRESSU] });
    await renderApp(`/orders/${ORDER_ID}`, { backend });
    await userEvent.setup().click(await screen.findByRole("button", { name: a.move }));
    expect(await screen.findByText(en.departments.noOthers)).toBeInTheDocument();
  });

  it("shows a move with its reason and the departments' names in the history", async () => {
    const backend = backendWith(detail());
    backend.routes[`GET /orders/${ORDER_ID}/history`] = () =>
      json({
        items: [
          {
            request_id: "00000000-0000-4000-8000-0000000000aa",
            changed_at: "2026-12-12T11:00:00Z",
            changed_by: USERS.planner.id,
            changed_by_email: USERS.planner.email,
            changed_by_visible: true,
            entries: [
              { entity_type: "order", entity_id: ORDER_ID, action: "update", field: "department_id", old_value: THERMO.id, new_value: PRESSU.id, reason: "Demo reason" },
              { entity_type: "order", entity_id: ORDER_ID, action: "update", field: "department_source", old_value: "customer", new_value: "manual", reason: "Demo reason" },
            ],
          },
        ],
        total: 1,
        limit: 20,
        offset: 0,
        names: { [THERMO.id]: THERMO.name, [PRESSU.id]: PRESSU.name },
      });
    await renderApp(`/orders/${ORDER_ID}`, { backend });
    expect(await screen.findByText(`${DEPARTMENT}: ${THERMO.name} → ${PRESSU.name} · reason: Demo reason`)).toBeInTheDocument();
    const { customer, manual } = en.orders.departmentSource;
    expect(screen.getByText(new RegExp(`${customer} → ${manual}`))).toBeInTheDocument();
  });

  it("says a deviating LDM in words and in the language's numbers (D143)", async () => {
    await setLanguage("fi");
    try {
      const finding = { code: "line_ldm_deviates", severity: "warning" as const, path: "lines[0].declared_ldm", detail: "5.50:8.00" };
      await renderApp(`/orders/${ORDER_ID}`, { backend: backendWith(detail({ findings: [finding] })) });
      const panel = await screen.findByRole("region", { name: fi.orders.detail.sections.findings });
      expect(panel).toHaveTextContent(`${fi.orders.finding.line_ldm_deviates} · annettu 5,5, laskettu 8`);
    } finally {
      await setLanguage("en");
    }
  });

  it("says that a time is the place's local time also before the place is chosen", async () => {
    const base = draft();
    const order = { ...base, pickup_location_id: null, names: { ...base.names, pickup_location: null } };
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend: backendWith(order) });
    expect(await screen.findByText(f.localTime)).toBeInTheDocument();
    expect(screen.getByText(en.orders.detail.timezoneNote.replace("{{timezone}}", "Europe/Berlin"))).toBeInTheDocument();
    expect(screen.getByDisplayValue("06:00")).toBeInTheDocument();
  });
});

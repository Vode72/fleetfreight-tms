import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { components } from "../../api/schema";
import type { AuthUser } from "../../auth/roles";
import en from "../../i18n/en.json";
import { DEPARTMENTS, json, mockBackend, USERS, type MockBackend } from "../../test/mockBackend";
import { renderApp } from "../../test/renderApp";

type CustomerDetail = components["schemas"]["CustomerDetail"];
type CustomerItem = components["schemas"]["CustomerItem"];
type SiteDetail = components["schemas"]["SiteDetail"];
type DuplicateItem = components["schemas"]["DuplicateItem"];

const PAPER = "00000000-0000-4000-8000-0000000000a1";
const OWN = "00000000-0000-4000-8000-0000000000a2";
const GROUP = "00000000-0000-4000-8000-0000000000a3";
const SITE = "00000000-0000-4000-8000-0000000000b1";
const form = en.customers.form;

const DETAIL: CustomerDetail = {
  id: PAPER,
  type: "customer",
  name: "Demo Paper Oy",
  business_id: "DEMO-1",
  vat_id: null,
  eori: null,
  country: "FI",
  street: "Demo Street 1",
  postal_code: "40100",
  city: "Jyväskylä",
  billing_country: null,
  billing_street: null,
  billing_postal_code: null,
  billing_city: null,
  payment_terms_days: 14,
  credit_limit: "5000.00",
  credit_limit_visible: true,
  note_internal: null,
  note_documents: null,
  default_delivery_time_type: null,
  po_required: false,
  customer_reference_required: false,
  pallet_exchange_agreed: false,
  is_occasional: false,
  default_department_id: DEPARTMENTS[0].id,
  invoice_customer_id: null,
  default_department: { ...DEPARTMENTS[0], archived: false },
  invoice_customer: null,
  archived_at: null,
};

const item = (extra: Partial<CustomerItem> = {}): CustomerItem => ({
  id: PAPER,
  name: "Demo Paper Oy",
  type: "customer",
  city: "Jyväskylä",
  country: "FI",
  business_id: "DEMO-1",
  department_name: DEPARTMENTS[0].name,
  invoice_customer_name: null,
  is_occasional: false,
  archived_at: null,
  ...extra,
});

const SITE_DETAIL: SiteDetail = {
  id: SITE,
  customer_id: PAPER,
  customer: { id: PAPER, name: "Demo Paper Oy", archived: false },
  name: "Demo Paper Yard",
  country: "FI",
  address: "Demo Street 1",
  postal_code: "40100",
  city: "Jyväskylä",
  timezone: "Europe/Helsinki",
  latitude: null,
  longitude: null,
  has_loading_dock: true,
  tail_lift_required: null,
  forklift_available: null,
  side_loading_possible: false,
  max_vehicle_length_m: null,
  booking_required: false,
  requires_pickup_reference: false,
  requires_delivery_reference: false,
  note_internal: null,
  note_documents: null,
  archived_at: null,
};

const duplicate = (extra: Partial<DuplicateItem> = {}): DuplicateItem => ({
  id: PAPER,
  name: "Demo Paper Oy",
  customer_name: null,
  editable: true,
  street: "Demo Street 1",
  postal_code: "40100",
  city: "Jyväskylä",
  country: "FI",
  archived: false,
  reasons: ["name", "address"],
  ...extra,
});

const page = (items: unknown[]) => json({ items, total: items.length, limit: 25, offset: 0 });

function setUp(user: AuthUser = USERS.admin): MockBackend {
  const backend = mockBackend({ user });
  const { archived_at, ...site } = SITE_DETAIL;
  backend.routes["GET /customers"] = () =>
    page([item(), item({ id: OWN, name: "Demo Freight Oy", type: "own_company" })]);
  backend.routes["GET /customer-sites"] = () =>
    page([{ ...site, customer_name: "Demo Paper Oy", has_coordinates: false, archived_at }]);
  backend.routes[`GET /customers/${PAPER}`] = () => json(DETAIL);
  backend.routes[`GET /customers/${OWN}`] = () =>
    json({ ...DETAIL, id: OWN, name: "Demo Freight Oy", type: "own_company" });
  backend.routes[`GET /customer-sites/${SITE}`] = () => json(SITE_DETAIL);
  backend.routes["GET /lookups/time-zone"] = (call) =>
    json({ timezone: call.path.endsWith("NO") ? "Europe/Oslo" : "Europe/Helsinki" });
  backend.routes["GET /lookups/customers"] = () =>
    json({ items: [{ id: GROUP, name: "Demo Group Oy", city: "Espoo", country: "FI" }] });
  return backend;
}

const sent = (backend: MockBackend, method: string, path: string): unknown[] =>
  backend.callsTo(method, path).map((c) => JSON.parse(c.body) as unknown);
const button = (name: string) => screen.findByRole("button", { name });
const field = (label: string) => screen.findByRole("textbox", { name: new RegExp(`^${label.replace(/[()]/g, "\\$&")}`) });

async function openNew(user: ReturnType<typeof userEvent.setup>, name: string) {
  await user.click(await button(form.addCustomer));
  await user.type(await field(en.registers.columns.name), name);
}

describe("customers page", () => {
  it("lists the customers and marks the own company, which is not archived", async () => {
    const backend = setUp();
    await renderApp("/customers", { backend });
    const own = (await screen.findByText("Demo Freight Oy")).closest("tr");
    expect(within(own as HTMLElement).getByText(en.customers.ownCompany)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Archive Demo Paper Oy" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Archive Demo Freight Oy" })).toBeNull();
  });

  it("shows the contacts on a saved customer and site, not on a new one (D150)", async () => {
    const backend = setUp();
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    await user.click(await button(form.addCustomer));
    expect(within(await screen.findByRole("dialog")).queryByText(en.contacts.title)).toBeNull();
    await user.keyboard("{Escape}");
    await user.click(await button("Edit Demo Paper Oy"));
    const contacts = await screen.findByRole("region", { name: en.contacts.title });
    // Enter on the section's check box does not save the customer
    (await within(contacts).findByRole("checkbox", { name: en.registers.includeArchived })).focus();
    await user.keyboard("{Enter}");
    expect(backend.callsTo("PATCH", `/customers/${PAPER}`)).toHaveLength(0);
    await user.keyboard("{Escape}");
    await user.click(await screen.findByRole("tab", { name: en.customers.tabs.sites }));
    await user.click(await button(`Edit ${SITE_DETAIL.name}`));
    await screen.findByRole("region", { name: en.contacts.title });
    expect(backend.calls.filter((c) => c.path.startsWith("/contacts?")).map((c) => c.path)).toEqual([
      `/contacts?customer_id=${PAPER}&include_archived=false`,
      `/contacts?location_id=${SITE}&include_archived=false`,
    ]);
  });

  it("lets a viewer read the details only", async () => {
    const backend = setUp(USERS.viewer);
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    await user.click(await button("Open Demo Paper Oy"));
    expect(await screen.findByRole("heading", { name: form.viewCustomer })).toBeInTheDocument();
    expect(await field(en.registers.columns.name)).toBeDisabled();
    expect(screen.queryByRole("button", { name: en.registers.form.save })).toBeNull();
    expect(screen.queryByRole("button", { name: form.addCustomer })).toBeNull();
  });

  it.each([
    [{ credit_limit: null, credit_limit_visible: false }, form.creditLimitHidden],
    [{ credit_limit: null, credit_limit_visible: true }, form.creditLimitNone],
  ])("tells a hidden credit limit from none (%o)", async (extra, text) => {
    const backend = setUp(USERS.viewer);
    backend.routes[`GET /customers/${PAPER}`] = () => json({ ...DETAIL, ...extra });
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    await user.click(await button("Open Demo Paper Oy"));
    expect(await screen.findByRole("group", { name: form.creditLimit })).toHaveTextContent(text);
  });

  it("sends only the changed fields, and a planner cannot change the credit limit", async () => {
    const backend = setUp(USERS.planner);
    backend.routes[`PATCH /customers/${PAPER}`] = () => json(DETAIL);
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    await user.click(await button("Edit Demo Paper Oy"));
    const city = await field(en.registers.columns.city);
    expect(screen.getByRole("group", { name: form.creditLimit })).toHaveTextContent("5000.00");
    expect(screen.queryByRole("textbox", { name: form.creditLimit })).toBeNull();
    expect(screen.getByText(form.creditLimitAdmin)).toBeInTheDocument();
    await user.clear(city);
    await user.type(city, "Turku");
    await user.click(await button(`Choose ${form.invoiceCustomer}`));
    await user.type(screen.getByPlaceholderText(form.searchHint), "group");
    await user.click(await screen.findByRole("button", { name: /Demo Group Oy/ }));
    await user.click(await button(en.registers.form.save));
    await waitFor(() => {
      expect(sent(backend, "PATCH", `/customers/${PAPER}`)).toEqual([{ city: "Turku", invoice_customer_id: GROUP, accepted_duplicates: [] }]);
    });
    expect(screen.queryByRole("button", { name: "Archive Demo Paper Oy" })).toBeNull();
  });

  it("shows the own company to a planner without editing", async () => {
    const backend = setUp(USERS.planner);
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    await user.click(await button("Edit Demo Freight Oy"));
    expect(await screen.findByText(form.ownCompanyAdmin)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: en.registers.form.save })).toBeNull();
  });

  it("creates the site with the customer and suggests its time zone from the country", async () => {
    const backend = setUp();
    backend.routes["POST /customers"] = () => json({ ...DETAIL, site: SITE_DETAIL }, 201);
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    await openNew(user, "Demo Oslo AS");
    await user.click(screen.getByRole("checkbox", { name: form.createSite }));
    const zone = await field(en.registers.form.timezone);
    await waitFor(() => {
      expect(zone).toHaveValue("Europe/Helsinki");
    });
    const country = await field(en.registers.columns.country);
    await user.clear(country);
    await user.type(country, "NO");
    await waitFor(() => {
      expect(zone).toHaveValue("Europe/Oslo");
    });
    // set by hand, it no longer follows the country
    await user.type(zone, "x");
    await user.clear(country);
    await user.type(country, "FI");
    expect(zone).toHaveValue("Europe/Oslox");
    await user.type(await field(form.creditLimit), "1 500,50");
    await user.click(await button(en.registers.form.save));
    await waitFor(() => {
      expect(sent(backend, "POST", "/customers")[0]).toMatchObject({
        name: "Demo Oslo AS",
        country: "FI",
        credit_limit: "1500.50",
        create_site: true,
        site_name: null,
        site_timezone: "Europe/Oslox",
        accepted_duplicates: [],
      });
    });
  });

  it("shows the server's field errors on their fields", async () => {
    const backend = setUp();
    backend.routes["POST /customers"] = () =>
      json(
        {
          detail: [
            { type: "required", loc: ["body", "name"], msg: "x" },
            { type: "vat_id", loc: ["body", "vat_id"], msg: "x" },
          ],
        },
        422,
      );
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    await user.click(await button(form.addCustomer));
    await user.click(await button(en.registers.form.save));
    expect(await screen.findByText(en.registers.errors.required)).toBeInTheDocument();
    expect(screen.getByText(en.registers.errors.vatId)).toBeInTheDocument();
    expect(await field(en.registers.columns.name)).toHaveFocus();
  });
});

describe("duplicates", () => {
  const problem = (extra: object) => json({ detail: { code: "possible_duplicates", customers: [], sites: [], ...extra } }, 409);

  it("warns, and saves anyway with exactly the shown rows accepted", async () => {
    const backend = setUp();
    let first = true;
    backend.routes["POST /customers"] = () => {
      if (!first) return json({ ...DETAIL, site: null }, 201);
      first = false;
      return problem({
        customers: [duplicate()],
        sites: [duplicate({ id: SITE, name: "Demo Yard", customer_name: "Demo Paper Oy", reasons: ["address"] })],
      });
    };
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    await openNew(user, "Demo Paper");
    await user.click(await button(en.registers.form.save));
    const notice = await screen.findByRole("alert", { name: en.customers.duplicates.possible });
    expect(within(notice).getByText("nearly the same name, same address")).toBeInTheDocument();
    await user.click(within(notice).getByRole("button", { name: en.customers.duplicates.saveAnyway }));
    await waitFor(() => {
      expect(sent(backend, "POST", "/customers")[1]).toMatchObject({ accepted_duplicates: [PAPER, SITE] });
    });
  });

  it("warns on an edit too, and saves with the shown rows accepted", async () => {
    const backend = setUp();
    let first = true;
    backend.routes[`PATCH /customers/${PAPER}`] = () => {
      if (!first) return json(DETAIL);
      first = false;
      return problem({ customers: [duplicate({ id: GROUP, reasons: ["vat_id"] })] });
    };
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    await user.click(await button("Edit Demo Paper Oy"));
    await user.type(await field(form.vatId), "FI12345678");
    await user.click(await button(en.registers.form.save));
    expect(await screen.findByText(en.customers.duplicates.reasons.vat_id)).toBeInTheDocument();
    await user.click(await button(en.customers.duplicates.saveAnyway));
    await waitFor(() => {
      expect(sent(backend, "PATCH", `/customers/${PAPER}`)[1]).toEqual({ vat_id: "FI12345678", accepted_duplicates: [GROUP] });
    });
  });

  it("forgets the shown rows when the form changes", async () => {
    const backend = setUp();
    backend.routes["POST /customers"] = () => problem({ customers: [duplicate()] });
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    await openNew(user, "Demo Paper");
    await user.click(await button(en.registers.form.save));
    await button(en.customers.duplicates.saveAnyway);
    await user.type(await field(en.registers.columns.name), " Two");
    expect(screen.queryByRole("button", { name: en.customers.duplicates.saveAnyway })).toBeNull();
  });

  it("opens the existing row with Use this", async () => {
    const backend = setUp();
    backend.routes["POST /customers"] = () => problem({ customers: [duplicate()] });
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    await openNew(user, "Demo Paper");
    await user.click(await button(en.registers.form.save));
    await user.click(await button("Use Demo Paper Oy"));
    expect(await screen.findByRole("heading", { name: form.editCustomer })).toBeInTheDocument();
    expect(await screen.findByDisplayValue("Demo Paper Oy")).toBeInTheDocument();
  });

  it.each([
    [USERS.admin, true],
    [USERS.planner, false],
  ])("an archived row with the same name: only an admin restores it (%o)", async (role, restores) => {
    const backend = setUp(role);
    backend.routes["POST /customers"] = () =>
      problem({ code: "name_taken", customers: [duplicate({ archived: true, reasons: [] })] });
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    await openNew(user, "Demo Paper Oy");
    await user.click(await button(en.registers.form.save));
    const notice = await screen.findByRole("alert", { name: en.customers.duplicates.nameTaken });
    expect(within(notice).getByText(en.registers.archived)).toBeInTheDocument();
    expect(within(notice).getByText(en.customers.duplicates.nameTakenHint)).toBeInTheDocument();
    expect(within(notice).queryByRole("button", { name: en.customers.duplicates.saveAnyway })).toBeNull();
    if (restores) {
      await user.click(within(notice).getByRole("button", { name: "Restore Demo Paper Oy" }));
      expect(await screen.findByText(en.registers.archive.restoreCustomerText)).toBeInTheDocument();
    } else {
      expect(within(notice).getByText(en.customers.duplicates.askAdmin)).toBeInTheDocument();
      expect(within(notice).queryByRole("button")).toBeNull();
    }
  });
});

describe("archiving", () => {
  it.each([
    ["customers", PAPER, "Demo Paper Oy", en.registers.archive.archiveCustomerText],
    ["customer-sites", SITE, "Demo Paper Yard", en.registers.archive.archiveText],
  ])("archives through %s", async (path, id, label, text) => {
    const backend = setUp();
    backend.routes[`POST /${path}/${id}/archive`] = () => json({ id, archived_at: "2026-12-23T10:00:00Z" });
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    if (path === "customer-sites") await user.click(await screen.findByRole("tab", { name: en.customers.tabs.sites }));
    await user.click(await button(`Archive ${label}`));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(text)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: en.registers.archive.archive }));
    await waitFor(() => {
      expect(backend.callsTo("POST", `/${path}/${id}/archive`)).toHaveLength(1);
    });
  });

  it("opens an archived customer for reading", async () => {
    const backend = setUp();
    backend.routes["GET /customers"] = () => page([item({ archived_at: "2026-12-01T00:00:00Z" })]);
    backend.routes[`GET /customers/${PAPER}`] = () => json({ ...DETAIL, archived_at: "2026-12-01T00:00:00Z" });
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    await user.click(await button("Open Demo Paper Oy"));
    expect(await field(en.registers.columns.name)).toBeDisabled();
    expect(screen.queryByRole("button", { name: en.registers.form.save })).toBeNull();
  });
});

describe("customer sites", () => {
  it("keeps the saved time zone in the saved country and warns about old coordinates", async () => {
    const backend = setUp();
    backend.routes[`GET /customer-sites/${SITE}`] = () =>
      json({ ...SITE_DETAIL, country: "ES", timezone: "Atlantic/Canary", latitude: "28.1", longitude: "-15.4" });
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    await user.click(await screen.findByRole("tab", { name: en.customers.tabs.sites }));
    await user.click(await button("Edit Demo Paper Yard"));
    const country = await field(en.registers.columns.country);
    const zone = await field(en.registers.form.timezone);
    await user.type(country, "{Backspace}");
    expect(zone).toHaveValue("");
    await user.type(country, "S");
    expect(zone).toHaveValue("Atlantic/Canary");
    expect(screen.queryByText(form.coordinatesOld)).toBeNull();
    await user.clear(country);
    await user.type(country, "NO");
    await waitFor(() => {
      expect(zone).toHaveValue("Europe/Oslo");
    });
    expect(screen.getByText(form.coordinatesOld)).toBeInTheDocument();
  });

  it("closes the customer search with Escape and keeps the form and the focus", async () => {
    const backend = setUp();
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    await user.click(await screen.findByRole("tab", { name: en.customers.tabs.sites }));
    await user.click(await button(form.addSite));
    await user.click(await button(`Choose ${form.customer}`));
    await user.type(screen.getByPlaceholderText(form.searchHint), "group");
    (await screen.findByRole("button", { name: /Demo Group Oy/ })).focus();
    await user.keyboard("{Escape}");
    expect(screen.getByRole("heading", { name: form.addSite })).toBeInTheDocument();
    expect(await button(`Choose ${form.customer}`)).toHaveFocus();
  });

  it("edits a site; its time zone stays until the country changes", async () => {
    const backend = setUp(USERS.planner);
    backend.routes[`PATCH /customer-sites/${SITE}`] = () =>
      json({ detail: [{ type: "dock_and_tail_lift", loc: ["body"], msg: "x" }] }, 422);
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    await user.click(await screen.findByRole("tab", { name: en.customers.tabs.sites }));
    expect(await button("Archive Demo Paper Yard")).toBeInTheDocument();
    await user.click(await button("Edit Demo Paper Yard"));
    const tailLift = await screen.findByRole("combobox", { name: form.tailLift });
    expect(backend.calls.some((c) => c.path.startsWith("/lookups/time-zone"))).toBe(false);
    await user.selectOptions(tailLift, en.registers.yes);
    await user.click(await button(en.registers.form.save));
    expect(await screen.findByText(en.registers.errors.dockAndTailLift)).toBeInTheDocument();
    expect(tailLift).toHaveFocus();
    expect(sent(backend, "PATCH", `/customer-sites/${SITE}`)).toEqual([{ tail_lift_required: true, accepted_duplicates: [] }]);
  });

  it("asks for the customer of a new site", async () => {
    const backend = setUp();
    backend.routes["POST /customer-sites"] = () =>
      json({ detail: [{ type: "uuid_parsing", loc: ["body", "customer_id"], msg: "x" }] }, 422);
    const user = userEvent.setup();
    await renderApp("/customers", { backend });
    await user.click(await screen.findByRole("tab", { name: en.customers.tabs.sites }));
    await user.click(await button(form.addSite));
    await user.click(await button(en.registers.form.save));
    expect(await screen.findByText(en.registers.errors.required)).toBeInTheDocument();
    expect(await button(`Choose ${form.customer}`)).toHaveFocus();
    expect(sent(backend, "POST", "/customer-sites")[0]).toMatchObject({ customer_id: "", has_loading_dock: null });
  });
});

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { AuthUser } from "../../auth/roles";
import en from "../../i18n/en.json";
import { json, mockBackend, USERS, type MockBackend } from "../../test/mockBackend";
import { renderApp } from "../../test/renderApp";
import { CONSIGNEE_ID, CUSTOMER_ID, detail, ORDER_ID, WAREHOUSE_ID } from "./fixtures";

/** The faster order form (D149): side panel, earlier consignees, required marks, times, packages. */

const NEW_CUSTOMER = "00000000-0000-4000-8000-0000000000c9";
const NEW_SITE = "00000000-0000-4000-8000-0000000000d9";
const f = en.orders.form;
const field = en.orders.detail.field;
const lineField = f.lineField;

const CUSTOMER = {
  id: NEW_CUSTOMER,
  name: "Demo New Oy",
  type: "customer",
  country: "FI",
  city: "Turku",
  po_required: false,
  customer_reference_required: false,
  default_delivery_time_type: null,
  note_internal: null,
  archived_at: null,
};
const SITE = {
  id: NEW_SITE,
  customer_id: NEW_CUSTOMER,
  customer: { id: NEW_CUSTOMER, name: "Demo New Oy", archived: false },
  name: "Demo New Oy, Turku",
  country: "FI",
  city: "Turku",
  address: null,
  postal_code: null,
  timezone: "Europe/Helsinki",
  booking_required: false,
  requires_pickup_reference: false,
  requires_delivery_reference: false,
};
const PAIR = {
  consignee: { ...CUSTOMER, id: CONSIGNEE_ID, name: "Demo Papier GmbH", country: "DE", city: "Hamburg" },
  delivery_location: {
    ...SITE,
    id: WAREHOUSE_ID,
    name: "Demo Lager",
    type: "customer_site",
    city: "Hamburg",
    country: "DE",
    timezone: "Europe/Berlin",
  },
};

function setUp(user: AuthUser = USERS.planner): MockBackend {
  const backend = mockBackend({ user });
  backend.routes["GET /lookups/customers"] = () => json({ items: [] });
  backend.routes["GET /lookups/locations"] = () => json({ items: [] });
  backend.routes["GET /lookups/time-zone"] = () => json({ timezone: "Europe/Helsinki" });
  backend.routes["GET /lookups/earlier-consignees"] = () => json({ items: [] });
  backend.routes["POST /orders/required-fields"] = () => json({ fields: [] });
  backend.routes[`GET /customers/${NEW_CUSTOMER}`] = () => json(CUSTOMER);
  return backend;
}

const lastBody = (backend: MockBackend, path: string) => {
  const call = backend.callsTo("POST", path).at(-1);
  if (!call) throw new Error(`no POST ${path}`);
  return JSON.parse(call.body) as Record<string, unknown>;
};
const chosen = (label: string) => screen.getByRole("group", { name: label });

async function newOrder(backend: MockBackend) {
  await renderApp("/orders/new", { backend });
  await screen.findByRole("form", { name: f.newTitle });
  return userEvent.setup();
}

async function openPanel(user: ReturnType<typeof userEvent.setup>, label: string, text: string, button: string) {
  await user.click(screen.getByRole("button", { name: `${f.choose} ${label}` }));
  await user.type(screen.getByLabelText(label), text);
  await user.click(screen.getByRole("button", { name: button }));
  return screen.findByRole("dialog");
}

describe("a new customer or site from the order form", () => {
  it("keeps the order's inputs and chooses the new customer and its site", async () => {
    const backend = setUp();
    backend.routes["POST /customers"] = () => json({ ...CUSTOMER, site: SITE }, 201);
    const user = await newOrder(backend);
    await user.type(screen.getByLabelText(field.customer_reference), "DEMO-REF-9");
    const panel = await openPanel(user, field.shipper_customer_id, "Demo New Oy", f.newCustomer);
    // only the necessary fields first; the typed text is the name
    expect(within(panel).getByDisplayValue("Demo New Oy")).toBeInTheDocument();
    expect(within(panel).queryByText(en.customers.form.sections.billing)).toBeNull();
    await user.click(within(panel).getByRole("checkbox", { name: en.customers.form.createSite }));
    expect(within(panel).getByText(en.customers.form.streetMissing)).toBeInTheDocument();
    await user.click(within(panel).getByRole("button", { name: en.registers.form.save }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(lastBody(backend, "/customers")).toMatchObject({ name: "Demo New Oy", create_site: true });
    expect(backend.callsTo("POST", "/orders")).toHaveLength(0);
    expect(chosen(field.shipper_customer_id)).toHaveTextContent("Demo New Oy");
    expect(chosen(field.pickup_location_id)).toHaveTextContent("Demo New Oy, Turku");
    expect(chosen(field.delivery_location_id)).toHaveTextContent(f.notChosen);
    expect(screen.getByLabelText(field.customer_reference)).toHaveValue("DEMO-REF-9");
    expect(screen.getByRole("button", { name: `${f.change} ${field.shipper_customer_id}` })).toHaveFocus();

    // a site for the pickup starts from the shipper
    backend.routes["POST /customer-sites"] = () => json({ ...SITE, id: WAREHOUSE_ID, name: "Demo Second Site" }, 201);
    await user.click(screen.getByRole("button", { name: `${f.change} ${field.pickup_location_id}` }));
    await user.type(screen.getByLabelText(field.pickup_location_id), "Demo Second Site");
    await user.click(screen.getByRole("button", { name: f.newPlace }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: en.registers.form.save }));
    await waitFor(() => {
      expect(chosen(field.pickup_location_id)).toHaveTextContent("Demo Second Site");
    });
    expect(lastBody(backend, "/customer-sites")).toMatchObject({ customer_id: NEW_CUSTOMER, name: "Demo Second Site" });
  });

  it("adds a contact of the orderer and chooses it (D150)", async () => {
    const backend = setUp();
    backend.routes["POST /customers"] = () => json({ ...CUSTOMER, site: null }, 201);
    backend.routes["GET /lookups/contacts"] = () => json({ items: [] });
    const user = await newOrder(backend);
    const customerPanel = await openPanel(user, field.customer_id, "Demo New Oy", f.newCustomer);
    await user.click(within(customerPanel).getByRole("button", { name: en.registers.form.save }));
    await waitFor(() => {
      expect(chosen(field.customer_id)).toHaveTextContent("Demo New Oy");
    });
    const saved = { id: NEW_SITE, name: "Demo Laine", title: "Demo Coordinator", role: "orders" };
    backend.routes["POST /contacts"] = () => json(saved, 201);
    await openPanel(user, field.contact_id, "Demo Laine", f.newContact);
    const panel = await screen.findByRole("dialog", { name: en.contacts.add });
    // the typed text is the name, the role is orders, and the first one is offered as primary
    await user.click(await within(panel).findByRole("button", { name: en.registers.form.save }));
    await waitFor(() => {
      expect(chosen(field.contact_id)).toHaveTextContent("Demo Laine (Demo Coordinator)");
    });
    expect(lastBody(backend, "/contacts")).toEqual({
      customer_id: NEW_CUSTOMER,
      name: "Demo Laine",
      title: null,
      role: "orders",
      phone: null,
      email: null,
      language: "fi",
      is_primary: true,
    });
    expect(backend.callsTo("POST", "/orders")).toHaveLength(0);
  });

  it("fills in the orderer's primary contact for orders, which can be changed and cleared (D150)", async () => {
    const backend = setUp();
    const contact = (n: number, name: string) => ({ id: `00000000-0000-4000-8000-00000000000${String(n)}`, name, title: null });
    const laine = contact(1, "Demo Laine");
    backend.routes["GET /lookups/customers"] = () =>
      json({
        items: [
          { ...CUSTOMER, orders_contact: laine },
          { ...CUSTOMER, id: CONSIGNEE_ID, name: "Demo Papier GmbH", orders_contact: contact(2, "Demo Weber") },
          { ...CUSTOMER, id: CUSTOMER_ID, name: "Demo Paper Oy", orders_contact: null },
        ],
      });
    backend.routes["GET /lookups/contacts"] = () => json({ items: [{ ...contact(3, "Demo Virtanen"), role: "invoicing", is_primary: false }] });
    const user = await newOrder(backend);
    const choose = async (label: string, button: string, name: RegExp, search = "Demo") => {
      await user.click(screen.getByRole("button", { name: `${button} ${label}` }));
      if (search) await user.type(screen.getByLabelText(label), search);
      await user.click(await screen.findByRole("button", { name }));
    };
    await choose(field.customer_id, f.choose, /^Demo New Oy/);
    expect(chosen(field.contact_id)).toHaveTextContent("Demo Laine");
    // one chosen by hand stays when the same orderer is chosen again
    await choose(field.contact_id, f.change, /^Demo Virtanen/, "");
    await choose(field.customer_id, f.change, /^Demo New Oy/);
    expect(chosen(field.contact_id)).toHaveTextContent("Demo Virtanen");
    // and goes with its orderer, also when the new one has nobody to offer
    await choose(field.customer_id, f.change, /^Demo Papier GmbH/);
    expect(chosen(field.contact_id)).toHaveTextContent("Demo Weber");
    await user.click(screen.getByRole("button", { name: `${f.clear} ${field.contact_id}` }));
    await choose(field.customer_id, f.change, /^Demo Papier GmbH/);
    expect(chosen(field.contact_id)).toHaveTextContent(f.notChosen);
    await choose(field.customer_id, f.change, /^Demo New Oy/);
    await choose(field.customer_id, f.change, /^Demo Paper Oy/);
    expect(chosen(field.contact_id)).toHaveTextContent(f.notChosen);
  });

  it("fills in the contact of an existing orderer the duplicate warning found", async () => {
    const backend = setUp();
    const row = { id: NEW_CUSTOMER, name: "Demo New Oy", customer_name: null, editable: true, street: null, postal_code: null, city: "Turku", country: "FI", archived: false, reasons: ["name"] };
    backend.routes["POST /customers"] = () => json({ detail: { code: "possible_duplicates", customers: [row], sites: [] } }, 409);
    backend.routes["GET /lookups/contacts"] = () => json({ items: [{ id: NEW_SITE, name: "Demo Laine", title: null, role: "orders", is_primary: true }] });
    const user = await newOrder(backend);
    const panel = await openPanel(user, field.customer_id, "Demo New", f.newCustomer);
    await user.click(within(panel).getByRole("button", { name: en.registers.form.save }));
    await user.click(await within(panel).findByRole("button", { name: "Use Demo New Oy" }));
    await waitFor(() => {
      expect(chosen(field.contact_id)).toHaveTextContent("Demo Laine");
    });
  });

  it("chooses the existing orderer of a found site also when its contacts cannot be read", async () => {
    const backend = setUp();
    const row = { id: NEW_SITE, name: SITE.name, customer_name: "Demo New Oy", editable: true, street: null, postal_code: null, city: "Turku", country: "FI", archived: false, reasons: ["name"] };
    backend.routes["POST /customers"] = () => json({ detail: { code: "possible_duplicates", customers: [], sites: [row] } }, 409);
    backend.routes[`GET /customer-sites/${NEW_SITE}`] = () => json(SITE);
    backend.routes["GET /lookups/contacts"] = () => json({ detail: "error" }, 500);
    const user = await newOrder(backend);
    const panel = await openPanel(user, field.customer_id, "Demo New", f.newCustomer);
    await user.click(within(panel).getByRole("button", { name: en.registers.form.save }));
    await user.click(await within(panel).findByRole("button", { name: `Use ${SITE.name}` }));
    await waitFor(() => {
      expect(chosen(field.customer_id)).toHaveTextContent("Demo New Oy");
    });
    expect(chosen(field.contact_id)).toHaveTextContent(f.notChosen);
  });

  it("does not fill in the contact of a saved order by itself", async () => {
    const backend = setUp();
    backend.routes[`GET /orders/${ORDER_ID}`] = () => json(detail());
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    await screen.findByLabelText(field.customer_reference);
    expect(chosen(field.contact_id)).toHaveTextContent(f.notChosen);
    expect(backend.calls.filter((c) => c.path.startsWith("/lookups/contacts"))).toHaveLength(0);
  });

  it("shows the rest of the fields on request, and closing leaves the search as it was", async () => {
    const user = await newOrder(setUp());
    const panel = await openPanel(user, field.customer_id, "Demo Ne", f.newCustomer);
    await user.click(within(panel).getByRole("button", { name: en.customers.form.showAll }));
    expect(within(panel).getByText(en.customers.form.sections.billing)).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByLabelText(field.customer_id)).toHaveValue("Demo Ne");
  });

  it("takes the existing row of a duplicate warning, also a site's customer", async () => {
    const backend = setUp();
    const row = { id: NEW_SITE, name: SITE.name, customer_name: "Demo New Oy", editable: true, street: null, postal_code: null, city: "Turku", country: "FI", archived: false, reasons: ["name"] };
    backend.routes["POST /customers"] = () =>
      json({ detail: { code: "possible_duplicates", customers: [], sites: [row] } }, 409);
    const user = await newOrder(backend);
    const panel = await openPanel(user, field.consignee_customer_id, "Demo New", f.newCustomer);
    await user.click(within(panel).getByRole("button", { name: en.registers.form.save }));
    const use = await within(panel).findByRole("button", { name: `Use ${SITE.name}` });
    await user.click(use); // the site cannot be read: nothing is chosen
    expect(await within(panel).findByText(en.registers.errors.loadFailed)).toBeInTheDocument();
    backend.routes[`GET /customer-sites/${NEW_SITE}`] = () => json(SITE);
    // an archived customer cannot be on an order, though its site is still in use
    backend.routes[`GET /customers/${NEW_CUSTOMER}`] = () => json({ ...CUSTOMER, archived_at: "2026-12-01T00:00:00Z" });
    await user.click(use);
    expect(await within(panel).findByText(en.customers.duplicates.customerArchived)).toBeInTheDocument();
    expect(chosen(field.delivery_location_id)).toHaveTextContent(f.notChosen);
    backend.routes[`GET /customers/${NEW_CUSTOMER}`] = () => json(CUSTOMER);
    await user.click(use);
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(chosen(field.consignee_customer_id)).toHaveTextContent("Demo New Oy");
    expect(chosen(field.delivery_location_id)).toHaveTextContent(SITE.name);
  });
});

describe("the panel over the form", () => {
  it("keeps the focus inside, and Escape closes only the question on top of it", async () => {
    const backend = setUp(USERS.admin);
    const row = { id: NEW_CUSTOMER, name: "Demo New Oy", customer_name: null, editable: true, street: null, postal_code: null, city: "Turku", country: "FI", archived: true, reasons: [] };
    backend.routes["POST /customers"] = () => json({ detail: { code: "name_taken", customers: [row], sites: [] } }, 409);
    let restored = false;
    backend.routes[`POST /customers/${NEW_CUSTOMER}/unarchive`] = () => {
      restored = true;
      return json({ id: NEW_CUSTOMER, archived_at: null });
    };
    const user = await newOrder(backend);
    const panel = await openPanel(user, field.customer_id, "Demo New Oy", f.newCustomer);
    const save = within(panel).getByRole("button", { name: en.registers.form.save });
    save.focus();
    await user.tab();
    expect(within(panel).getByRole("button", { name: en.registers.form.close })).toHaveFocus();
    await user.tab({ shift: true });
    expect(save).toHaveFocus();
    await user.click(save);
    const restore = await within(panel).findByRole("button", { name: "Restore Demo New Oy" });
    await user.click(restore);
    await screen.findByRole("alertdialog");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(panel).toBeInTheDocument();
    await user.click(restore);
    const question = await screen.findByRole("alertdialog");
    await user.click(within(question).getByRole("button", { name: en.registers.archive.restore }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(restored).toBe(true);
    expect(chosen(field.customer_id)).toHaveTextContent("Demo New Oy");
  });
});

describe("suggestions and hints", () => {
  it("fills the consignee and the delivery place with one click, and the term's place follows", async () => {
    const backend = setUp();
    backend.routes[`GET /orders/${ORDER_ID}`] = () =>
      json(detail({ incoterm_code: "DAP", incoterm_place: null, names: { ...detail().names, consignee: null, delivery_location: null } }));
    backend.routes["GET /lookups/earlier-consignees"] = () => json({ items: [PAIR] });
    backend.routes[`GET /customers/${CUSTOMER_ID}`] = () => json({ ...CUSTOMER, note_internal: "Demo: call before loading" });
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();
    expect(await screen.findByRole("note", { name: f.ordererNote })).toHaveTextContent("Demo: call before loading");
    // the note is not copied into the order's own
    expect(screen.queryByDisplayValue(/call before loading/)).toBeNull();
    const earlier = await screen.findByRole("group", { name: f.earlier });
    await user.click(within(earlier).getByRole("button", { name: /Demo Papier GmbH · Demo Lager, Hamburg, DE/ }));
    expect(chosen(field.consignee_customer_id)).toHaveTextContent("Demo Papier GmbH");
    expect(chosen(field.delivery_location_id)).toHaveTextContent("Demo Lager");
    expect(screen.getByLabelText(field.incoterm_place)).toHaveValue("Hamburg");
  });

  it("marks what the server requires, and works without the marks when the call fails", async () => {
    const backend = setUp();
    backend.routes["POST /orders/required-fields"] = (call) => {
      const { load_type } = JSON.parse(call.body) as { load_type: string | null };
      if (load_type === "FTL") return json({}, 500);
      return json({ fields: ["load_type", "pickup.earliest_date", "lines[0].weight_kg", "lines[0].size"] });
    };
    const user = await newOrder(backend);
    const weight = screen.getByLabelText(lineField.weight_kg);
    await waitFor(() => {
      expect(weight).toHaveAccessibleDescription(f.requiredMark);
    });
    expect(screen.getByLabelText(field.pickup_earliest_date)).toHaveAccessibleDescription(f.requiredMark);
    expect(screen.getByLabelText(lineField.quantity)).not.toHaveAccessibleDescription();
    expect(screen.getByText(new RegExp(f.sizeRequired.slice(0, 20)))).toBeInTheDocument();
    expect(lastBody(backend, "/orders/required-fields")).toMatchObject({ lines: [{ pallet_type: null }], load_type: null });
    await user.selectOptions(screen.getByLabelText(field.load_type), "FTL");
    await waitFor(() => {
      expect(weight).not.toHaveAccessibleDescription();
    });
    await user.type(weight, "100");
    expect(weight).toHaveValue("100");
  });
});

describe("times and packages", () => {
  it("reads short times when the field is left and refuses an unclear one", async () => {
    const user = await newOrder(setUp());
    const earliest = screen.getByLabelText(field.pickup_earliest_time);
    const latest = screen.getByLabelText(field.pickup_latest_time);
    await user.type(earliest, "7-1530");
    await user.tab();
    expect(earliest).toHaveValue("07:00");
    expect(latest).toHaveValue("15:30");
    await user.clear(latest);
    await user.type(latest, "4pm");
    expect(screen.queryByText(f.invalidTime)).toBeNull();
    await user.tab();
    expect(latest).toHaveValue("4pm");
    expect(latest).toBeInvalid();
    expect(screen.getByText(f.invalidTime)).toBeInTheDocument();
  });

  it("chooses the package type from the list and keeps an old text as a choice", async () => {
    const backend = setUp();
    const order = detail();
    const [line] = order.lines;
    if (!line) throw new Error("no line");
    order.lines = [{ ...line, package_type: "Demo pall" }];
    backend.routes[`GET /orders/${ORDER_ID}`] = () => json(order);
    await renderApp(`/orders/${ORDER_ID}?edit=1`, { backend });
    const user = userEvent.setup();
    const select = await screen.findByRole("combobox", { name: field.package_type });
    expect(select).toHaveValue("Demo pall");
    expect(within(select).getByRole("option", { name: "Demo pall (old value)" })).toBeInTheDocument();
    await user.selectOptions(select, en.orders.packageType.piece);
    expect(select).toHaveValue("piece");
    await user.selectOptions(select, "Demo pall");
    expect(select).toHaveValue("Demo pall");
  });
});

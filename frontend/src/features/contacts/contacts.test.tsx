import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { AuthUser } from "../../auth/roles";
import en from "../../i18n/en.json";
import { json, mockBackend, USERS, type MockBackend } from "../../test/mockBackend";
import { renderApp } from "../../test/renderApp";
import type { ContactItem } from "./contacts";

const c = en.contacts;
const CARRIER = "00000000-0000-4000-8000-0000000000c1";
const TERMINAL = "00000000-0000-4000-8000-0000000000d1";
const CARRIERS = `/contacts?carrier_id=${CARRIER}&include_archived=false`;

const contact = (n: number, extra: Partial<ContactItem> = {}): ContactItem => ({
  id: `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`,
  name: `Demo Contact ${String(n)}`,
  title: null,
  role: "operations",
  phone: "+999 100 0101",
  email: "dispatch@demo.example.com",
  contact_details_visible: true,
  language: "fi",
  is_primary: false,
  archived_at: null,
  ...extra,
});

function setup(items: ContactItem[], user: AuthUser = USERS.planner, canEdit = true): MockBackend {
  const backend = mockBackend({ user });
  const carrier = { id: CARRIER, name: "Demo Trans GmbH", type: "subcontractor", agreement: "contract", country: "DE", archived_at: null };
  backend.routes["GET /carriers"] = () => json({ items: [carrier], total: 1, limit: 50, offset: 0 });
  backend.routes["GET /contacts"] = () =>
    json({ items, can_edit: canEdit, suggested_language: "de", languages: ["de", "en", "fi"] });
  return backend;
}

async function openCarrier(backend: MockBackend) {
  await renderApp("/registers", { backend });
  await userEvent.click(await screen.findByRole("tab", { name: en.registers.tabs.carriers }));
  await userEvent.click(await screen.findByRole("button", { name: "Contacts: Demo Trans GmbH" }));
  return screen.findByRole("dialog", { name: "Demo Trans GmbH" });
}

const sent = (backend: MockBackend, method: string, path: string) =>
  JSON.parse(backend.callsTo(method, path)[0]?.body ?? "null") as unknown;

describe("contacts (D150)", () => {
  it("shows a carrier's contacts with their role, details and what is missing", async () => {
    const backend = setup([contact(1, { is_primary: true, title: "Demo Dispatcher" }), contact(2, { phone: null, language: null })]);
    const panel = await openCarrier(backend);
    const rows = await within(panel).findAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("Demo Contact 1, Demo Dispatcher");
    expect(rows[0]).toHaveTextContent(c.role.operations);
    expect(rows[0]).toHaveTextContent(c.primary);
    expect(rows[0]).toHaveTextContent("Finnish");
    expect(within(rows[0] as HTMLElement).getByRole("link", { name: "+999 100 0101" })).toHaveAttribute("href", "tel:+9991000101");
    expect(rows[1]).toHaveTextContent("Missing: phone, language");
  });

  it("adds a contact: the role's first one is offered as primary, with the country's language", async () => {
    const backend = setup([]);
    backend.routes["POST /contacts"] = () => json(contact(3), 201);
    const panel = await openCarrier(backend);
    await userEvent.click(await within(panel).findByRole("button", { name: c.add }));
    const form = await screen.findByRole("dialog", { name: c.add });
    expect(within(form).getByLabelText(new RegExp(c.fields.name))).toHaveAccessibleDescription(c.nameHint);
    const primary = within(form).getByRole("checkbox", { name: c.primaryChoice });
    expect(primary).not.toBeChecked();
    await userEvent.type(within(form).getByLabelText(new RegExp(c.fields.name)), "Demo Dispatch");
    await userEvent.selectOptions(within(form).getByLabelText(new RegExp(c.fields.role)), "operations");
    expect(primary).toBeChecked();
    expect(form).toHaveTextContent("Missing: phone, email.");
    await userEvent.click(within(form).getByRole("button", { name: en.registers.form.save }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: c.add })).not.toBeInTheDocument();
    });
    expect(sent(backend, "POST", "/contacts")).toEqual({
      carrier_id: CARRIER,
      name: "Demo Dispatch",
      title: null,
      role: "operations",
      phone: null,
      email: null,
      language: "de",
      is_primary: true,
    });
    expect(backend.callsTo("GET", CARRIERS)).toHaveLength(2);
  });

  it("tells whose mark a new primary contact takes, and leaves it off when there is one already", async () => {
    const backend = setup([contact(1, { is_primary: true })]);
    const panel = await openCarrier(backend);
    await userEvent.click(await within(panel).findByRole("button", { name: c.add }));
    const form = await screen.findByRole("dialog", { name: c.add });
    await userEvent.selectOptions(within(form).getByLabelText(new RegExp(c.fields.role)), "operations");
    const primary = within(form).getByRole("checkbox", { name: c.primaryChoice });
    expect(primary).not.toBeChecked();
    await userEvent.click(primary);
    expect(form).toHaveTextContent("Replaces Demo Contact 1 as the primary contact.");
  });

  it("tells what a new role does to the primary mark", async () => {
    const backend = setup([contact(1, { is_primary: true }), contact(2, { role: "orders", is_primary: true })]);
    const panel = await openCarrier(backend);
    await userEvent.click(await within(panel).findByRole("button", { name: "Edit Demo Contact 1" }));
    const form = await screen.findByRole("dialog", { name: c.edit });
    const primary = within(form).getByRole("checkbox", { name: c.primaryChoice });
    const role = within(form).getByLabelText(new RegExp(c.fields.role));
    expect(primary).toBeChecked();
    await userEvent.selectOptions(role, "orders"); // has a primary contact already
    expect(primary).not.toBeChecked();
    expect(form).toHaveTextContent("No longer the primary contact for Dispatch.");
    await userEvent.selectOptions(role, "customs"); // the first one there
    expect(primary).toBeChecked();
  });

  it("reads the list again when a choice was refused", async () => {
    const row = contact(1);
    const backend = setup([row]);
    backend.routes[`PATCH /contacts/${row.id}`] = () => json({ detail: "row_archived" }, 409);
    const panel = await openCarrier(backend);
    await userEvent.click(await within(panel).findByRole("button", { name: "Make primary: Demo Contact 1" }));
    expect(await within(panel).findByRole("alert")).toHaveTextContent(en.registers.errors.rowArchived);
    expect(backend.callsTo("GET", CARRIERS)).toHaveLength(2);
  });

  it("sends only the changed fields and shows the server's field errors", async () => {
    const row = contact(1);
    const backend = setup([row]);
    backend.routes[`PATCH /contacts/${row.id}`] = () =>
      json({ detail: [{ type: "phone", loc: ["body", "phone"], msg: "" }] }, 422);
    const panel = await openCarrier(backend);
    await userEvent.click(await within(panel).findByRole("button", { name: "Edit Demo Contact 1" }));
    const form = await screen.findByRole("dialog", { name: c.edit });
    const phone = within(form).getByLabelText(c.fields.phone);
    await userEvent.clear(phone);
    await userEvent.type(phone, "12");
    await userEvent.click(within(form).getByRole("button", { name: en.registers.form.save }));
    expect(await within(form).findByText(en.registers.errors.phone)).toBeInTheDocument();
    expect(phone).toHaveFocus();
    expect(sent(backend, "PATCH", `/contacts/${row.id}`)).toEqual({ phone: "12" });
  });

  it("chooses the primary contact and archives after a question", async () => {
    const row = contact(1);
    const backend = setup([row]);
    backend.routes[`PATCH /contacts/${row.id}`] = () => json(row);
    backend.routes[`POST /contacts/${row.id}/archive`] = () => json({ id: row.id, archived_at: "2026-12-25T10:00:00Z" });
    const panel = await openCarrier(backend);
    await userEvent.click(await within(panel).findByRole("button", { name: "Make primary: Demo Contact 1" }));
    await waitFor(() => {
      expect(backend.callsTo("GET", CARRIERS)).toHaveLength(2);
    });
    expect(sent(backend, "PATCH", `/contacts/${row.id}`)).toEqual({ is_primary: true });
    // the archived row leaves the list, and the focus stays in the section
    backend.routes["GET /contacts"] = () => json({ items: [], can_edit: true, suggested_language: "de", languages: ["de"] });
    await userEvent.click(within(panel).getByRole("button", { name: "Archive Demo Contact 1" }));
    const question = await screen.findByRole("alertdialog");
    expect(question).toHaveTextContent(en.registers.archive.archiveContactText);
    await userEvent.click(within(question).getByRole("button", { name: en.registers.archive.archive }));
    await waitFor(() => {
      expect(backend.callsTo("GET", CARRIERS)).toHaveLength(3);
    });
    expect(await within(panel).findByText(c.empty)).toBeInTheDocument();
    await waitFor(() => {
      expect(within(panel).getByRole("region", { name: c.title })).toHaveFocus();
    });
  });

  it("tells a viewer that phone and email are not visible and offers no changes", async () => {
    const backend = setup([contact(1, { phone: null, email: null, contact_details_visible: false })], USERS.viewer, false);
    const panel = await openCarrier(backend);
    const row = await within(panel).findByRole("listitem");
    expect(row).toHaveTextContent(`${c.detailsLabel}: ${c.hidden}`);
    expect(row).not.toHaveTextContent("Missing");
    expect(within(row).queryByRole("button")).not.toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: c.add })).not.toBeInTheDocument();
  });

  it("lets a viewer read a terminal's contacts", async () => {
    const backend = setup([contact(1, { phone: null, email: null, contact_details_visible: false })], USERS.viewer, false);
    const terminal = { id: TERMINAL, name: "Demo Terminal", city: null, country: "FI", loading_docks: 4, cold_storage: false, temperature_min: null, temperature_max: null, reefer_plug_count: null, has_coordinates: false, archived_at: null };
    backend.routes["GET /terminals"] = () => json({ items: [terminal], total: 1, limit: 50, offset: 0 });
    await renderApp("/registers", { backend });
    await userEvent.click(await screen.findByRole("tab", { name: en.registers.tabs.terminals }));
    expect(screen.queryByRole("button", { name: "Edit Demo Terminal" })).not.toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Contacts: Demo Terminal" }));
    const panel = await screen.findByRole("dialog", { name: "Demo Terminal" });
    expect(await within(panel).findByText("Demo Contact 1")).toBeInTheDocument();
  });

  it("saves a contact over the terminal form without saving the form", async () => {
    const backend = setup([]);
    const terminal = {
      id: TERMINAL,
      name: "Demo Terminal",
      address: null,
      postal_code: null,
      city: "Lahti",
      country: "FI",
      timezone: "Europe/Helsinki",
      latitude: null,
      longitude: null,
      loading_docks: 4,
      cold_storage: false,
      temperature_min: null,
      temperature_max: null,
      reefer_plug_count: null,
      booking_required: false,
      max_vehicle_length_m: null,
      side_loading_possible: false,
      forklift_available: null,
      mobile_ramp_available: null,
      has_coordinates: false,
      archived_at: null,
    };
    backend.routes["GET /terminals"] = () => json({ items: [terminal], total: 1, limit: 50, offset: 0 });
    backend.routes[`GET /terminals/${TERMINAL}`] = () => json(terminal);
    backend.routes["POST /contacts"] = () => json(contact(3), 201);
    await renderApp("/registers", { backend });
    await userEvent.click(await screen.findByRole("tab", { name: en.registers.tabs.terminals }));
    await userEvent.click(await screen.findByRole("button", { name: "Edit Demo Terminal" }));
    const terminalForm = await screen.findByRole("dialog", { name: en.registers.form.editTerminal });
    await userEvent.click(await within(terminalForm).findByRole("button", { name: c.add }));
    const form = await screen.findByRole("dialog", { name: c.add });
    await userEvent.type(within(form).getByLabelText(new RegExp(c.fields.name)), "Demo Gate{Enter}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: c.add })).not.toBeInTheDocument();
    });
    expect(sent(backend, "POST", "/contacts")).toMatchObject({ location_id: TERMINAL, name: "Demo Gate" });
    expect(backend.callsTo("PATCH", `/terminals/${TERMINAL}`)).toHaveLength(0);
    expect(terminalForm).toBeInTheDocument();
  });
});

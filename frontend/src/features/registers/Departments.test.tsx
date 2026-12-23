import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import en from "../../i18n/en.json";
import { empty, json, mockBackend, USERS } from "../../test/mockBackend";
import { renderApp } from "../../test/renderApp";

const A = "00000000-0000-4000-8000-0000000000d1";
const B = "00000000-0000-4000-8000-0000000000d2";
const C = "00000000-0000-4000-8000-0000000000d3";
const OLD = "00000000-0000-4000-8000-0000000000d4";

interface Row {
  id: string;
  name: string;
  sort_order: number;
  archived_at: string | null;
}

/** A fake register that keeps the rows, so a reload shows what was saved. */
function backendWithDepartments(user: (typeof USERS)[keyof typeof USERS] = USERS.admin) {
  const backend = mockBackend({ user });
  let rows: Row[] = [
    { id: A, name: "Demo A", sort_order: 1, archived_at: null },
    { id: B, name: "Demo B", sort_order: 2, archived_at: null },
    { id: C, name: "Demo C", sort_order: 3, archived_at: null },
    { id: OLD, name: "Demo Old", sort_order: 1, archived_at: "2026-12-01T10:00:00Z" },
  ];
  backend.routes["GET /departments"] = (call) => {
    const q = new URL(call.path, "http://x").searchParams;
    const search = q.get("search")?.toLowerCase() ?? "";
    const items = rows.filter(
      (r) => (q.get("include_archived") === "true" || !r.archived_at) && r.name.toLowerCase().includes(search),
    );
    return json({ items, total: items.length, limit: 200, offset: 0 });
  };
  backend.routes["PUT /departments/order"] = (call) => {
    const ids = (JSON.parse(call.body) as { department_ids: string[] }).department_ids;
    const active = ids.map((id) => rows.find((r) => r.id === id)).filter((r) => r !== undefined);
    rows = [...active, ...rows.filter((r) => r.archived_at)];
    return json({ items: active, total: active.length, limit: 200, offset: 0 });
  };
  return backend;
}

async function open(backend: ReturnType<typeof mockBackend>) {
  await renderApp("/registers", { backend });
  await userEvent.click(await screen.findByRole("tab", { name: en.registers.tabs.departments }));
  return screen.findByRole("table", { name: en.registers.tabs.departments });
}

function names(): (string | null)[] {
  return screen.getAllByRole("rowheader").map((cell) => cell.textContent);
}

describe("departments (D148)", () => {
  it.each([USERS.planner, USERS.viewer])("is read-only for $role", async (user) => {
    await open(backendWithDepartments(user));

    expect(names()).toEqual(["Demo A", "Demo B", "Demo C"]);
    expect(screen.queryByRole("button", { name: en.registers.form.addDepartment })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Demo A/ })).not.toBeInTheDocument();
  });

  it("moves a department and returns the focus to it", async () => {
    const backend = backendWithDepartments();
    await open(backend);
    expect(screen.getByRole("button", { name: "Move Demo A up" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Move Demo C down" })).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: "Move Demo C up" }));

    await waitFor(() => {
      expect(names()).toEqual(["Demo A", "Demo C", "Demo B"]);
    });
    expect(JSON.parse(backend.callsTo("PUT", "/departments/order")[0]?.body ?? "")).toEqual({ department_ids: [A, C, B] });
    expect(screen.getByRole("button", { name: "Move Demo C up" })).toHaveFocus();

    // at the top, "up" is off: the focus goes to "down"
    await userEvent.click(screen.getByRole("button", { name: "Move Demo C up" }));
    await waitFor(() => {
      expect(names()).toEqual(["Demo C", "Demo A", "Demo B"]);
    });
    expect(screen.getByRole("button", { name: "Move Demo C down" })).toHaveFocus();
  });

  it("says when the list had changed, and offers no moves while a search hides rows", async () => {
    const backend = backendWithDepartments();
    backend.routes["PUT /departments/order"] = () => json({ detail: "departments_changed" }, 409);
    await open(backend);

    await userEvent.click(screen.getByRole("button", { name: "Move Demo A down" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(en.registers.errors.departmentsChanged);
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Move Demo A down" })).toHaveFocus();
    });

    await userEvent.type(screen.getByLabelText(en.registers.search), "demo b");
    await waitFor(() => {
      expect(names()).toEqual(["Demo B"]);
    });
    expect(screen.queryByRole("button", { name: "Move Demo B up" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Edit Demo B" })).toBeInTheDocument();
  });

  it("adds a department; a name on an archived row says where to restore it", async () => {
    const backend = backendWithDepartments();
    backend.routes["POST /departments"] = () => json({ detail: "name_taken_archived" }, 409);
    await open(backend);
    await userEvent.click(screen.getByRole("button", { name: en.registers.form.addDepartment }));
    const dialog = await screen.findByRole("dialog", { name: en.registers.form.addDepartment });

    await userEvent.click(within(dialog).getByRole("button", { name: en.registers.form.save }));
    expect(within(dialog).getByText(en.registers.errors.required)).toBeInTheDocument();
    expect(backend.callsTo("POST", "/departments")).toHaveLength(0);

    await userEvent.type(within(dialog).getByLabelText(/^Name/), "Demo Old");
    await userEvent.click(within(dialog).getByRole("button", { name: en.registers.form.save }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(en.registers.errors.nameTakenArchived);

    backend.routes["POST /departments"] = () => json({ id: OLD, name: "Demo New", sort_order: 4, archived_at: null }, 201);
    await userEvent.click(within(dialog).getByRole("button", { name: en.registers.form.save }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  it("renames a department found by search", async () => {
    const backend = backendWithDepartments();
    backend.routes[`PATCH /departments/${B}`] = () => json({ id: B, name: "Demo X", sort_order: 2, archived_at: null });
    await open(backend);
    await userEvent.type(screen.getByLabelText(en.registers.search), "demo b");
    await waitFor(() => {
      expect(names()).toEqual(["Demo B"]);
    });

    await userEvent.click(screen.getByRole("button", { name: "Edit Demo B" }));
    const input = within(await screen.findByRole("dialog")).getByLabelText(/^Name/);
    expect(input).toHaveValue("Demo B");
    await userEvent.clear(input);
    await userEvent.type(input, "Demo X{Enter}");

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(JSON.parse(backend.callsTo("PATCH", `/departments/${B}`)[0]?.body ?? "")).toEqual({ name: "Demo X" });
  });

  it("tells what archiving does and restores an archived department", async () => {
    const backend = backendWithDepartments();
    backend.routes[`POST /departments/${A}/archive`] = () => json({ id: A, archived_at: "2026-12-23T10:00:00Z" });
    backend.routes[`POST /departments/${OLD}/unarchive`] = () => empty(500);
    await open(backend);

    await userEvent.click(screen.getByRole("button", { name: "Archive Demo A" }));
    const question = await screen.findByRole("alertdialog");
    expect(question).toHaveTextContent(en.registers.archive.archiveDepartmentText);
    await userEvent.click(within(question).getByRole("button", { name: en.registers.archive.archive }));
    await waitFor(() => {
      expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    });

    await userEvent.click(screen.getByRole("checkbox", { name: en.registers.includeArchived }));
    await userEvent.click(await screen.findByRole("button", { name: "Restore Demo Old" }));
    expect(screen.queryByRole("button", { name: "Move Demo Old up" })).not.toBeInTheDocument();
    const restore = await screen.findByRole("alertdialog");
    await userEvent.click(within(restore).getByRole("button", { name: en.registers.archive.restore }));
    expect(await within(restore).findByRole("alert")).toHaveTextContent(en.registers.errors.saveFailed);
  });
});

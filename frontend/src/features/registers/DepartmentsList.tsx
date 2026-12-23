import { useCallback, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import { useCanEditDepartments } from "./ArchiveDialog";
import { DepartmentForm } from "./DepartmentForm";
import { saveFailure, type ErrorKey } from "./editing";
import { RegisterList, type Column } from "./RegisterList";
import { AddButton, useListEditing } from "./RegisterLists";
import type { FetchPage } from "./useRegisterList";

type DepartmentItem = components["schemas"]["DepartmentItem"];
type Step = -1 | 1;

const ALL = 200;

/**
 * Osastot (D141, D148): the company's own short list. Admins add, rename, order and archive;
 * everyone else reads. The order here is the order in every choice.
 */
export function DepartmentsList() {
  const { t } = useTranslation();
  const canEdit = useCanEditDepartments();
  const edit = useListEditing("departments");
  const [loaded, setLoaded] = useState<{ rows: DepartmentItem[]; complete: boolean }>({ rows: [], complete: false });
  // The active rows in their order; null while a search hides some, when moving would mislead.
  const ordered = loaded.complete ? loaded.rows.filter((row) => !row.archived_at) : null;
  const [moving, setMoving] = useState(false);
  const [error, setError] = useState<ErrorKey | null>(null);
  // The list is loaded again after a move: the keyboard focus returns to the moved row.
  const focusAfterMove = useRef<{ id: string; step: Step } | null>(null);

  const fetchPage = useCallback<FetchPage<DepartmentItem>>(async (query, signal) => {
    const { data } = await api.GET("/departments", { params: { query: { ...query, limit: ALL } }, signal });
    if (data) setLoaded({ rows: data.items, complete: !query.search && data.total === data.items.length });
    return data;
  }, []);

  const columns = useMemo<Column<DepartmentItem>[]>(
    () => [{ id: "name", header: t("registers.columns.name"), cell: (r) => r.name }],
    [t],
  );

  const move = async (id: string, step: Step) => {
    if (!ordered) return;
    const ids = ordered.map((row) => row.id);
    const from = ids.indexOf(id);
    ids.splice(from, 1);
    ids.splice(from + step, 0, id);
    setMoving(true);
    setError(null);
    focusAfterMove.current = { id, step };
    try {
      const result = await api.PUT("/departments/order", { body: { department_ids: ids } });
      if (!result.data) setError(saveFailure(result.response.status, result.error).message);
    } catch {
      setError("registers.errors.saveFailed");
    }
    setMoving(false);
    edit.saved();
  };

  const saved = () => {
    setError(null);
    edit.saved();
  };

  const moveButton = (row: DepartmentItem, step: Step) => {
    const position = ordered?.findIndex((r) => r.id === row.id) ?? -1;
    if (!ordered || position < 0) return null;
    const enabled = (p: Step) => position + p >= 0 && position + p < ordered.length;
    const up = step === -1;
    return (
      <button
        type="button"
        aria-label={t(up ? "registers.form.moveUpRow" : "registers.form.moveDownRow", { label: row.name })}
        title={t(up ? "registers.form.moveUp" : "registers.form.moveDown")}
        disabled={moving || !enabled(step)}
        ref={(node) => {
          const wanted = focusAfterMove.current;
          if (!node || moving || wanted?.id !== row.id) return;
          // At the end of the list the same direction is off: focus the other one.
          if (step === (enabled(wanted.step) ? wanted.step : -wanted.step)) {
            focusAfterMove.current = null;
            node.focus();
          }
        }}
        onClick={() => void move(row.id, step)}
      >
        <span aria-hidden="true">{up ? "↑" : "↓"}</span>
      </button>
    );
  };

  return (
    <>
      {error && (
        <p role="alert" className="register-error">
          {t(error)}
        </p>
      )}
      <RegisterList
        label={t("registers.tabs.departments")}
        searchHint={t("registers.searchHint.departments")}
        columns={columns}
        fetchPage={fetchPage}
        filterKey=""
        refreshKey={edit.refreshKey}
        toolbarActions={
          canEdit && (
            <AddButton
              label={t("registers.form.addDepartment")}
              onClick={() => {
                edit.setEditing("new");
              }}
            />
          )
        }
        rowActions={
          canEdit
            ? (row) => (
                <>
                  {moveButton(row, -1)}
                  {moveButton(row, 1)}
                  {edit.rowActions(row, row.name, true)}
                </>
              )
            : undefined
        }
      />
      {edit.editing && (
        <DepartmentForm
          departmentId={edit.editing === "new" ? null : edit.editing}
          currentName={loaded.rows.find((row) => row.id === edit.editing)?.name ?? ""}
          onSaved={saved}
          onClose={() => {
            edit.setEditing(null);
          }}
        />
      )}
      {edit.archiveDialog}
    </>
  );
}

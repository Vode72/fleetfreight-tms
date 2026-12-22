import { useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { DepartmentsNotice } from "../../departments/DepartmentsNotice";
import { useDepartments } from "../../departments/useDepartments";
import { EditPanel } from "../registers/EditPanel";
import { fieldLabel } from "./labels";
import type { NamedChoice } from "./orderForm";
import { ProblemNotice } from "./ProblemNotice";
import type { Problem } from "./problems";

/**
 * Siirrä osastolle (D141): a confirmed order's department. The reason is required when the order
 * already has one; an order confirmed before departments gets its first without a reason.
 */
export function MoveDepartmentPanel({
  current,
  reasonRequired,
  problem,
  busy,
  onClose,
  onConfirm,
}: {
  current: NamedChoice | null;
  /** The server's rule (`actions.move_reason_required`). */
  reasonRequired: boolean;
  /** Why the move was refused; the choices stay. */
  problem: Problem | null;
  busy: boolean;
  onClose: () => void;
  onConfirm: (input: { departmentId: string; reason?: string }) => Promise<void>;
}) {
  const { t } = useTranslation();
  const { state, retry } = useDepartments();
  const [departmentId, setDepartmentId] = useState("");
  const [reason, setReason] = useState("");
  const id = useId();
  const others = state.status === "ok" ? state.data.filter((d) => d.id !== current?.id) : [];
  const ready = departmentId !== "" && (!reasonRequired || reason.trim() !== "");
  const required = <span className="edit-required"> ({t("registers.form.required")})</span>;

  return (
    <EditPanel title={t("orders.actions.move")} onClose={onClose}>
      <form
        className="edit-form"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) void onConfirm({ departmentId, reason: reason.trim() || undefined });
        }}
      >
        <div className="edit-body">
          {problem && <ProblemNotice problem={problem} />}
          <p>{current ? t("orders.actions.moveText", { department: current.name }) : t("orders.actions.moveFirstText")}</p>
          <div className="edit-field">
            <label htmlFor={`${id}-department`}>
              {fieldLabel(t, "department_id")}
              {required}
            </label>
            <select
              id={`${id}-department`}
              required
              value={departmentId}
              onChange={(event) => {
                setDepartmentId(event.target.value);
              }}
            >
              <option value="">{t("departments.notChosen")}</option>
              {others.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
            <DepartmentsNotice state={state} retry={retry} />
            {state.status === "ok" && state.data.length > 0 && others.length === 0 && <strong className="departments-none">{t("departments.noOthers")}</strong>}
          </div>
          <div className="edit-field">
            <label htmlFor={`${id}-reason`}>
              {t("orders.actions.moveReason")}
              {reasonRequired && required}
            </label>
            <textarea
              id={`${id}-reason`}
              rows={3}
              maxLength={2000}
              required={reasonRequired}
              value={reason}
              onChange={(event) => {
                setReason(event.target.value);
              }}
            />
          </div>
        </div>
        <div className="edit-actions">
          <button type="button" onClick={onClose}>
            {t("orders.actions.moveKeep")}
          </button>
          <button type="submit" className="edit-primary" disabled={busy || !ready}>
            {t("orders.actions.moveConfirm")}
          </button>
        </div>
      </form>
    </EditPanel>
  );
}

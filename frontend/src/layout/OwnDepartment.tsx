import { useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../api/client";
import type { AuthUser } from "../auth/roles";
import { useAuth } from "../auth/useAuth";
import { DepartmentsNotice } from "../departments/DepartmentsNotice";
import { useDepartments } from "../departments/useDepartments";

/**
 * The user's own department (D141): suggested on orders whose orderer has no default. It limits
 * nothing the user sees. Saved at once; a refused save keeps the old one and says so.
 */
export function OwnDepartment({ user }: { user: AuthUser }) {
  const { t } = useTranslation();
  const { updateUser } = useAuth();
  const { state, retry } = useDepartments();
  const [status, setStatus] = useState<"idle" | "saving" | "saved" | "failed">("idle");
  const id = useId();
  const own = user.department_id ?? "";
  const departments = state.status === "ok" ? state.data : [];

  const save = async (departmentId: string) => {
    setStatus("saving");
    try {
      const { data } = await api.PATCH("/auth/me/preferences", { body: { department_id: departmentId || null } });
      if (data) updateUser(data);
      setStatus(data ? "saved" : "failed");
    } catch {
      setStatus("failed");
    }
  };

  return (
    <div className="user-settings-field">
      <label htmlFor={id}>{t("departments.own")}</label>
      <select
        id={id}
        value={own}
        disabled={status === "saving" || departments.length === 0}
        aria-describedby={`${id}-hint`}
        onChange={(event) => void save(event.target.value)}
      >
        <option value="">{t("departments.notChosen")}</option>
        {/* an archived own department is not offered, but the choice is not shown as empty */}
        {own !== "" && state.status === "ok" && !departments.some((d) => d.id === own) && <option value={own}>{t("departments.archived")}</option>}
        {departments.map((d) => (
          <option key={d.id} value={d.id}>
            {d.name}
          </option>
        ))}
      </select>
      <span id={`${id}-hint`} className="user-settings-hint">
        {t("departments.ownHint")}
      </span>
      <DepartmentsNotice state={state} retry={retry} />
      {status === "saved" && <span role="status">{t("departments.saved")}</span>}
      {status === "failed" && (
        <span role="alert" className="topbar-user-error">
          {t("departments.saveFailed")}
        </span>
      )}
    </div>
  );
}

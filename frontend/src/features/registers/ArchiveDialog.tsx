import { useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import { hasRole } from "../../auth/roles";
import { useAuth } from "../../auth/useAuth";
import { saveFailure } from "./editing";
import { ConfirmPanel } from "./EditPanel";

export type RegisterKind = "trucks" | "loadUnits" | "terminals" | "departments" | "customers" | "sites" | "contacts";

export interface ArchiveTarget {
  kind: RegisterKind;
  id: string;
  /** Registration or name, shown in the question. */
  label: string;
  /** True: the row is archived and the action restores it. */
  archived: boolean;
}

/**
 * Admins and planners edit the registers; viewers only read. UI convenience only: the API
 * checks the role on every write (see auth/roles.ts).
 */
export function useCanEditRegisters(): boolean {
  const { user } = useAuth();
  return hasRole(user, ["admin", "planner"]);
}

/** Departments are the company's structure: only admins add, rename, order and archive them (D148). */
export function useCanEditDepartments(): boolean {
  const { user } = useAuth();
  return hasRole(user, ["admin"]);
}

/** Kinds only an admin archives and restores (D148); closing a terminal changes the network. */
const ADMIN_ARCHIVES: readonly RegisterKind[] = ["terminals", "departments", "customers"];

export function useCanArchive(kind: RegisterKind): boolean {
  const { user } = useAuth();
  return hasRole(user, ADMIN_ARCHIVES.includes(kind) ? ["admin"] : ["admin", "planner"]);
}

async function send(target: ArchiveTarget) {
  const action = target.archived ? "unarchive" : "archive";
  switch (target.kind) {
    case "trucks":
      return action === "archive"
        ? api.POST("/trucks/{truck_id}/archive", { params: { path: { truck_id: target.id } } })
        : api.POST("/trucks/{truck_id}/unarchive", { params: { path: { truck_id: target.id } } });
    case "loadUnits":
      return action === "archive"
        ? api.POST("/load-units/{unit_id}/archive", { params: { path: { unit_id: target.id } } })
        : api.POST("/load-units/{unit_id}/unarchive", { params: { path: { unit_id: target.id } } });
    case "terminals":
      return action === "archive"
        ? api.POST("/terminals/{terminal_id}/archive", { params: { path: { terminal_id: target.id } } })
        : api.POST("/terminals/{terminal_id}/unarchive", { params: { path: { terminal_id: target.id } } });
    case "departments":
      return action === "archive"
        ? api.POST("/departments/{department_id}/archive", { params: { path: { department_id: target.id } } })
        : api.POST("/departments/{department_id}/unarchive", { params: { path: { department_id: target.id } } });
    case "customers":
      return action === "archive"
        ? api.POST("/customers/{customer_id}/archive", { params: { path: { customer_id: target.id } } })
        : api.POST("/customers/{customer_id}/unarchive", { params: { path: { customer_id: target.id } } });
    case "sites":
      return action === "archive"
        ? api.POST("/customer-sites/{site_id}/archive", { params: { path: { site_id: target.id } } })
        : api.POST("/customer-sites/{site_id}/unarchive", { params: { path: { site_id: target.id } } });
    case "contacts":
      return action === "archive"
        ? api.POST("/contacts/{contact_id}/archive", { params: { path: { contact_id: target.id } } })
        : api.POST("/contacts/{contact_id}/unarchive", { params: { path: { contact_id: target.id } } });
  }
}

/** Asks before archiving or restoring a row (D72: rows are archived, never deleted here). */
export function ArchiveDialog({
  target,
  onDone,
  onClose,
}: {
  target: ArchiveTarget;
  onDone: () => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const verb = target.archived ? "restore" : "archive";

  const confirm = async () => {
    setBusy(true);
    setError(null);
    try {
      const result = await send(target);
      if (result.data) {
        // The panel closes; no state update after this.
        onDone();
        return;
      }
      setError(t(saveFailure(result.response.status, result.error).message));
    } catch {
      setError(t("registers.errors.saveFailed"));
    }
    setBusy(false);
  };

  return (
    <ConfirmPanel
      title={t(`registers.archive.${verb}Title`, { label: target.label })}
      text={t(
        target.kind === "departments"
          ? `registers.archive.${verb}DepartmentText`
          : target.kind === "customers"
            ? `registers.archive.${verb}CustomerText`
            : target.kind === "contacts"
              ? `registers.archive.${verb}ContactText`
              : `registers.archive.${verb}Text`,
      )}
      confirmLabel={t(`registers.archive.${verb}`)}
      error={error}
      busy={busy}
      onConfirm={() => void confirm()}
      onClose={onClose}
    />
  );
}

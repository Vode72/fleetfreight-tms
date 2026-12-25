import { useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { ConfirmPanel, EditPanel } from "../registers/EditPanel";
import { CopyPanel } from "./CopyPanel";
import { MoveDepartmentPanel } from "./MoveDepartmentPanel";
import type { OrderDetail } from "./orderForm";
import type { Problem } from "./problems";

export type ActionName = "confirm" | "cancel" | "delete" | "move";

export interface ActionInput {
  /** The cancellation's or the move's. */
  reason?: string;
  /** The department an order is moved to (D141). */
  departmentId?: string;
}

/**
 * Orderin toiminnot (D130, D138), shown by `actions`: Muokkaa, Vahvista, Monista, Siirrä
 * osastolle, Peruuta and Poista luonnos. The bar sits under the findings panel, so the warnings are read before Vahvista: no
 * separate acknowledgement, the click is the decision (rule 8). Blocking findings disable it.
 */
export function OrderActions({
  order,
  busy,
  problem,
  onEdit,
  onAction,
}: {
  order: OrderDetail;
  busy: boolean;
  /** Why the last action was refused. */
  problem: Problem | null;
  onEdit: () => void;
  /** Runs the action. Resolves true when it succeeded. */
  onAction: (action: ActionName, input?: ActionInput) => Promise<boolean>;
}) {
  const { t } = useTranslation();
  const [asking, setAsking] = useState<"cancel" | "copy" | "delete" | "move" | null>(null);
  const [moveFailed, setMoveFailed] = useState(false);
  const { actions } = order;
  const blocking = order.findings.filter((f) => f.severity === "blocking").length;
  const warnings = order.findings.filter((f) => f.severity === "warning").length;
  const confirmNoteId = useId();

  if (!actions.can_edit && !actions.can_confirm && !actions.can_copy && !actions.can_cancel && !actions.can_delete) return null;

  return (
    <div className="order-actions" role="group" aria-label={t("orders.actions.label")}>
      {actions.can_confirm && (
        <p id={confirmNoteId} className="order-confirm-note">
          {blocking > 0
            ? t("orders.actions.confirmBlocked", { count: blocking })
            : warnings > 0
              ? t("orders.actions.confirmWithWarnings", { count: warnings })
              : t("orders.actions.confirmReady")}
        </p>
      )}
      <div className="order-actions-buttons">
        {actions.can_confirm && (
          <button
            type="button"
            className="edit-primary"
            disabled={busy || blocking > 0}
            aria-describedby={confirmNoteId}
            onClick={() => void onAction("confirm")}
          >
            {t("orders.actions.confirm")}
          </button>
        )}
        {actions.can_edit && (
          <button type="button" disabled={busy} onClick={onEdit}>
            {t("orders.actions.edit")}
          </button>
        )}
        {actions.can_copy && (
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setAsking("copy");
            }}
          >
            {t("orders.actions.copy")}
          </button>
        )}
        {actions.can_move_department && (
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setMoveFailed(false);
              setAsking("move");
            }}
          >
            {t("orders.actions.move")}
          </button>
        )}
        {actions.can_cancel && (
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setAsking("cancel");
            }}
          >
            {t("orders.actions.cancel")}
          </button>
        )}
        {actions.can_delete && (
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setAsking("delete");
            }}
          >
            {t("orders.actions.delete")}
          </button>
        )}
      </div>
      {asking === "copy" && (
        <CopyPanel
          source={order}
          onClose={() => {
            setAsking(null);
          }}
        />
      )}
      {asking === "cancel" && (
        <CancelPanel
          busy={busy}
          onClose={() => {
            setAsking(null);
          }}
          onConfirm={async (reason) => {
            if (await onAction("cancel", { reason })) setAsking(null);
          }}
        />
      )}
      {asking === "move" && (
        <MoveDepartmentPanel
          current={order.names.department}
          reasonRequired={actions.move_reason_required}
          problem={moveFailed ? problem : null}
          busy={busy}
          onClose={() => {
            setAsking(null);
          }}
          onConfirm={async (input) => {
            // A refusal keeps the panel, so the reason written is not lost.
            if (await onAction("move", input)) setAsking(null);
            else setMoveFailed(true);
          }}
        />
      )}
      {asking === "delete" && (
        <ConfirmPanel
          title={t("orders.actions.deleteTitle")}
          text={t("orders.actions.deleteText")}
          confirmLabel={t("orders.actions.delete")}
          error={null}
          busy={busy}
          onClose={() => {
            setAsking(null);
          }}
          onConfirm={() => {
            void onAction("delete").then((ok) => {
              if (!ok) setAsking(null);
            });
          }}
        />
      )}
    </div>
  );
}

/** Peruuta: the reason is required (D50, D130); an empty one cannot be sent. */
function CancelPanel({ busy, onClose, onConfirm }: { busy: boolean; onClose: () => void; onConfirm: (reason: string) => Promise<void> }) {
  const { t } = useTranslation();
  const [reason, setReason] = useState("");
  const id = useId();
  const ready = reason.trim() !== "";
  return (
    <EditPanel title={t("orders.actions.cancelTitle")} onClose={onClose} role="alertdialog">
      <form
        className="edit-form"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) void onConfirm(reason);
        }}
      >
        <div className="edit-body">
          <p>{t("orders.actions.cancelText")}</p>
          <div className="edit-field">
            <label htmlFor={id}>
              {t("orders.actions.cancelReason")}
              <span className="edit-required"> ({t("registers.form.required")})</span>
            </label>
            <textarea
              id={id}
              rows={3}
              maxLength={2000}
              required
              value={reason}
              onChange={(event) => {
                setReason(event.target.value);
              }}
            />
          </div>
        </div>
        <div className="edit-actions">
          <button type="button" onClick={onClose}>
            {t("orders.actions.keep")}
          </button>
          <button type="submit" className="edit-primary" disabled={busy || !ready}>
            {t("orders.actions.cancelConfirm")}
          </button>
        </div>
      </form>
    </EditPanel>
  );
}

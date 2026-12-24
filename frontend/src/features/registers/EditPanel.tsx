import { useEffect, useId, useRef, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import type { ErrorKey } from "./editing";

/** Tab goes round inside the panel: the form behind it is not to be saved from under it. */
function keepTabInside(event: KeyboardEvent, panel: HTMLElement | null) {
  const stops = panel?.querySelectorAll<HTMLElement>(
    ":is(a[href], button, input, select, textarea, summary):not(:disabled):not([tabindex='-1'])",
  );
  const first = stops?.[0];
  const last = stops?.[stops.length - 1];
  if (!panel || !first || !last) return;
  const active = document.activeElement;
  const outside = !panel.contains(active) || active === panel;
  if (event.shiftKey ? outside || active === first : !panel.contains(active) || active === last) {
    event.preventDefault();
    (event.shiftKey ? last : first).focus();
  }
}

/**
 * Side panel for a register form: on a desktop it slides in at the right, on a phone it fills the
 * screen (D81, registers.css). Escape and the backdrop close it; focus moves into the panel on
 * open and back to the button that opened it on close.
 */
export function EditPanel({
  title,
  onClose,
  children,
  role = "dialog",
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  role?: "dialog" | "alertdialog";
}) {
  const { t } = useTranslation();
  const titleId = useId();
  const panelRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const first = panelRef.current?.querySelector<HTMLElement>(
      "input:not([disabled]), select:not([disabled]), button[data-autofocus]",
    );
    (first ?? panelRef.current)?.focus();
    const onKey = (event: KeyboardEvent) => {
      // A question over another panel: Escape closes only the topmost.
      const topmost = [...document.querySelectorAll(".edit-panel")].at(-1) === panelRef.current;
      if (!topmost) return;
      if (event.key === "Escape") onClose();
      if (event.key === "Tab") keepTabInside(event, panelRef.current);
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      opener?.focus();
    };
    // Runs once per opening; onClose may change identity between renders.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="edit-layer">
      <button type="button" className="edit-backdrop" aria-label={t("registers.form.close")} tabIndex={-1} onClick={onClose} />
      <div
        ref={panelRef}
        className="edit-panel"
        data-kind={role}
        role={role}
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
      >
        <header className="edit-panel-header">
          <h2 id={titleId}>{title}</h2>
          <button type="button" className="edit-close" onClick={onClose}>
            {t("registers.form.close")}
          </button>
        </header>
        {children}
      </div>
    </div>
  );
}

/** Confirmation before archiving or restoring (the planner decides, rule 8). */
export function ConfirmPanel({
  title,
  text,
  confirmLabel,
  error,
  busy,
  onConfirm,
  onClose,
}: {
  title: string;
  text: string;
  confirmLabel: string;
  error: string | null;
  busy: boolean;
  onConfirm: () => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  return (
    <EditPanel title={title} onClose={onClose} role="alertdialog">
      <div className="edit-body">
        <p>{text}</p>
        {error && (
          <p role="alert" className="register-error">
            {error}
          </p>
        )}
      </div>
      <div className="edit-actions">
        <button type="button" onClick={onClose}>
          {t("registers.form.cancel")}
        </button>
        <button type="button" className="edit-primary" data-autofocus disabled={busy} onClick={onConfirm}>
          {confirmLabel}
        </button>
      </div>
    </EditPanel>
  );
}

interface FieldProps {
  label: string;
  /** Translation key of the error, if any. */
  error?: ErrorKey | undefined;
  required?: boolean;
  hint?: string;
}

export function useFieldIds(error: string | undefined, hint: string | undefined) {
  const id = useId();
  const errorId = `${id}-error`;
  const hintId = `${id}-hint`;
  const describedBy = [error ? errorId : null, hint ? hintId : null].filter(Boolean).join(" ") || undefined;
  return { id, errorId, hintId, describedBy };
}

export function FieldMessages({ error, hint, errorId, hintId }: { error?: ErrorKey | undefined; hint?: string | undefined; errorId: string; hintId: string }) {
  const { t } = useTranslation();
  return (
    <>
      {hint && (
        <span id={hintId} className="edit-hint">
          {hint}
        </span>
      )}
      {error && (
        <span id={errorId} className="edit-field-error">
          {t(error)}
        </span>
      )}
    </>
  );
}

export function TextField({
  label,
  error,
  required,
  hint,
  value,
  onChange,
  inputMode,
  maxLength,
  disabled,
}: FieldProps & {
  value: string;
  onChange: (value: string) => void;
  inputMode?: "text" | "decimal" | "numeric";
  maxLength?: number;
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  const ids = useFieldIds(error, hint);
  return (
    <div className="edit-field">
      <label htmlFor={ids.id}>
        {label}
        {required && <span className="edit-required"> ({t("registers.form.required")})</span>}
      </label>
      <input
        id={ids.id}
        type="text"
        value={value}
        inputMode={inputMode}
        maxLength={maxLength}
        disabled={disabled}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={ids.describedBy}
        onChange={(event) => {
          onChange(event.target.value);
        }}
      />
      <FieldMessages error={error} hint={hint} errorId={ids.errorId} hintId={ids.hintId} />
    </div>
  );
}

export function TextAreaField({
  label,
  error,
  hint,
  value,
  onChange,
  maxLength,
}: FieldProps & { value: string; onChange: (value: string) => void; maxLength?: number }) {
  const ids = useFieldIds(error, hint);
  return (
    <div className="edit-field edit-wide">
      <label htmlFor={ids.id}>{label}</label>
      <textarea
        id={ids.id}
        rows={3}
        value={value}
        maxLength={maxLength}
        aria-invalid={error ? true : undefined}
        aria-describedby={ids.describedBy}
        onChange={(event) => {
          onChange(event.target.value);
        }}
      />
      <FieldMessages error={error} hint={hint} errorId={ids.errorId} hintId={ids.hintId} />
    </div>
  );
}

export function SelectField({
  label,
  error,
  required,
  hint,
  value,
  options,
  onChange,
  emptyLabel,
}: FieldProps & {
  value: string;
  options: readonly { value: string; label: string }[];
  onChange: (value: string) => void;
  /** Offer an empty choice (optional field or "choose…"). */
  emptyLabel?: string;
}) {
  const { t } = useTranslation();
  const ids = useFieldIds(error, hint);
  return (
    <div className="edit-field">
      <label htmlFor={ids.id}>
        {label}
        {required && <span className="edit-required"> ({t("registers.form.required")})</span>}
      </label>
      <select
        id={ids.id}
        value={value}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={ids.describedBy}
        onChange={(event) => {
          onChange(event.target.value);
        }}
      >
        {emptyLabel !== undefined && <option value="">{emptyLabel}</option>}
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
      <FieldMessages error={error} hint={hint} errorId={ids.errorId} hintId={ids.hintId} />
    </div>
  );
}

export function CheckField({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label className="edit-check">
      <input
        type="checkbox"
        checked={checked}
        onChange={(event) => {
          onChange(event.target.checked);
        }}
      />
      {label}
    </label>
  );
}

/** Save and cancel at the bottom of a form, with the form-level error above them. */
export function FormFooter({ error, busy, onCancel }: { error: ErrorKey | null; busy: boolean; onCancel: () => void }) {
  const { t } = useTranslation();
  return (
    <>
      {error && (
        <p role="alert" className="register-error edit-form-error">
          {t(error)}
        </p>
      )}
      <div className="edit-actions">
        <button type="button" onClick={onCancel}>
          {t("registers.form.cancel")}
        </button>
        <button type="submit" className="edit-primary" disabled={busy}>
          {busy ? t("registers.form.saving") : t("registers.form.save")}
        </button>
      </div>
    </>
  );
}

import { createContext, useContext, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { findingDetail, findingLabel } from "./labels";
import { fieldElementId, findingsAt, isEditable, type Finding } from "./orderForm";

/**
 * Inputs of the order form. Each field knows its path (as the server's findings name it), so it
 * shows the findings for that path beside it and locks itself when the order's state does not let
 * it change (D138). Styles are the register forms' (`.edit-field`, theme tokens, `--input-bg`).
 */

export interface FormContextValue {
  /** `actions.editable_fields`: null = every field. */
  editable: readonly string[] | null;
  /** The server's findings (the order's, or a refused save's). */
  findings: readonly Finding[];
  /** Paths whose input is not readable (not a number, incomplete). */
  invalid: readonly string[];
  /** A request is running: nothing changes meanwhile. */
  busy: boolean;
}

export const FormContext = createContext<FormContextValue>({ editable: null, findings: [], invalid: [], busy: false });

/**
 * The state of one field: `path` is the finding path (`lines[0].weight_kg`), `rule` the
 * editing rule's name for it (`lines.weight_kg`; defaults to the path).
 */
export function useField(path: string, rule = path) {
  const ctx = useContext(FormContext);
  return {
    id: fieldElementId(path),
    disabled: ctx.busy || !isEditable(ctx.editable, rule),
    findings: findingsAt(ctx.findings, path),
    invalid: ctx.invalid.includes(path),
  };
}

const withDetail = (detail: string | null) => (detail ? ` · ${detail}` : "");

export function FindingMessages({ findings, id }: { findings: readonly Finding[]; id?: string }) {
  const { t } = useTranslation();
  if (findings.length === 0) return null;
  return (
    <ul className="order-field-findings" id={id}>
      {findings.map((finding, index) => (
        <li key={`${finding.code}-${String(index)}`} data-tone={finding.severity === "blocking" ? "severity-red" : "severity-orange"}>
          {`${t(finding.severity === "blocking" ? "orders.form.blockingShort" : "orders.form.warningShort")}: ${findingLabel(t, finding.code, finding.detail)}`}
          {withDetail(findingDetail(t, finding.code, finding.detail))}
        </li>
      ))}
    </ul>
  );
}

interface ShellProps {
  path: string;
  rule?: string;
  label: string;
  hint?: ReactNode;
  wide?: boolean;
  children: (field: { id: string; disabled: boolean; invalid: boolean; describedBy: string | undefined }) => ReactNode;
}

/** Label, input, hint, the input's own error and the findings for its path. */
export function Field({ path, rule, label, hint, wide, children }: ShellProps) {
  const { t } = useTranslation();
  const field = useField(path, rule);
  const hintId = `${field.id}-hint`;
  const messagesId = `${field.id}-messages`;
  const describedBy =
    [hint ? hintId : null, field.invalid || field.findings.length > 0 ? messagesId : null].filter(Boolean).join(" ") || undefined;
  return (
    <div className={wide ? "edit-field edit-wide" : "edit-field"}>
      <label id={`${field.id}-label`} htmlFor={field.id}>
        {label}
      </label>
      {children({ id: field.id, disabled: field.disabled, invalid: field.invalid || field.findings.some((f) => f.severity === "blocking"), describedBy })}
      {hint && (
        <span id={hintId} className="edit-hint">
          {hint}
        </span>
      )}
      <div id={messagesId}>
        {field.invalid && <span className="edit-field-error">{t("orders.form.invalidValue")}</span>}
        <FindingMessages findings={field.findings} />
      </div>
    </div>
  );
}

type InputMode = "text" | "decimal" | "numeric";

export function TextInput({
  path,
  rule,
  label,
  value,
  onChange,
  hint,
  maxLength,
  inputMode,
  wide,
  type = "text",
}: {
  path: string;
  rule?: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  hint?: ReactNode;
  maxLength?: number;
  inputMode?: InputMode;
  wide?: boolean;
  type?: "text" | "date" | "time";
}) {
  return (
    <Field path={path} rule={rule} label={label} hint={hint} wide={wide}>
      {(f) => (
        <input
          id={f.id}
          type={type}
          value={value}
          inputMode={inputMode}
          maxLength={maxLength}
          disabled={f.disabled}
          aria-invalid={f.invalid || undefined}
          aria-describedby={f.describedBy}
          onChange={(event) => {
            onChange(event.target.value);
          }}
        />
      )}
    </Field>
  );
}

export function TextArea({
  path,
  rule,
  label,
  value,
  onChange,
  hint,
}: {
  path: string;
  rule?: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  hint?: ReactNode;
}) {
  return (
    <Field path={path} rule={rule} label={label} hint={hint} wide>
      {(f) => (
        <textarea
          id={f.id}
          value={value}
          rows={2}
          maxLength={2000}
          disabled={f.disabled}
          aria-invalid={f.invalid || undefined}
          aria-describedby={f.describedBy}
          onChange={(event) => {
            onChange(event.target.value);
          }}
        />
      )}
    </Field>
  );
}

export function SelectInput<V extends string>({
  path,
  rule,
  label,
  value,
  options,
  onChange,
  emptyLabel,
  hint,
}: {
  path: string;
  rule?: string;
  label: string;
  value: V | "";
  options: readonly { value: V; label: string }[];
  onChange: (value: V | "") => void;
  /** Offer an empty choice with this label. */
  emptyLabel?: string;
  hint?: ReactNode;
}) {
  return (
    <Field path={path} rule={rule} label={label} hint={hint}>
      {(f) => (
        <select
          id={f.id}
          value={value}
          disabled={f.disabled}
          aria-invalid={f.invalid || undefined}
          aria-describedby={f.describedBy}
          onChange={(event) => {
            onChange(event.target.value as V | "");
          }}
        >
          {emptyLabel !== undefined && <option value="">{emptyLabel}</option>}
          {options.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
}

export function CheckInput({
  path,
  rule,
  label,
  checked,
  onChange,
}: {
  path: string;
  rule?: string;
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  const field = useField(path, rule);
  return (
    <label className="edit-check" htmlFor={field.id}>
      <input
        id={field.id}
        type="checkbox"
        checked={checked}
        disabled={field.disabled}
        onChange={(event) => {
          onChange(event.target.checked);
        }}
      />
      {label}
    </label>
  );
}

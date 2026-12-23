import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import { useLoad } from "../orders/useLoad";
import type { ErrorKey } from "../registers/editing";
import { FieldMessages, useFieldIds } from "../registers/EditPanel";
import { useDebouncedValue } from "../registers/useRegisterList";

export type LinkedRow = components["schemas"]["LinkedRow"];

const MIN_SEARCH = 2;

/** A customer chosen by searching (`/lookups/customers`): active ones only (D72). */
export function CustomerPicker({
  label,
  value,
  onChange,
  withoutOwnCompany = false,
  required,
  hint,
  error,
}: {
  label: string;
  value: LinkedRow | null;
  onChange: (value: LinkedRow | null) => void;
  /** Leaves our own company out of the results: it is never the paying company. */
  withoutOwnCompany?: boolean;
  required?: boolean;
  hint?: string;
  error?: ErrorKey | undefined;
}) {
  const { t } = useTranslation();
  const ids = useFieldIds(error, hint);
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const query = useDebouncedValue(text.trim(), 300);
  const active = open && query.length >= MIN_SEARCH;
  const loader = useCallback(
    async (signal: AbortSignal) => {
      if (!active) return [];
      const { data } = await api.GET("/lookups/customers", { params: { query: { search: query, limit: 10 } }, signal });
      if (!data) throw new Error("lookup failed");
      return data.items.filter((row) => !withoutOwnCompany || row.type !== "own_company");
    },
    [active, query, withoutOwnCompany],
  );
  const { state } = useLoad(`${String(active)}|${query}`, loader);

  // Closing the search removes the focused element: focus returns to the button that opened it.
  const openButton = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);
  useEffect(() => {
    if (wasOpen.current && !open) openButton.current?.focus();
    wasOpen.current = open;
  }, [open]);

  const choose = (next: LinkedRow | null) => {
    onChange(next);
    setOpen(false);
    setText("");
  };

  return (
    <div
      className="edit-field edit-wide"
      onKeyDown={(event) => {
        // Escape closes the search, not the whole panel with its unsaved values.
        if (open && event.key === "Escape") {
          event.nativeEvent.stopImmediatePropagation();
          event.stopPropagation();
          setOpen(false);
        }
      }}
    >
      <span id={`${ids.id}-label`}>
        {label}
        {required && <span className="edit-required"> ({t("registers.form.required")})</span>}
      </span>
      {!open ? (
        <div className="picker-value">
          <span role="group" aria-labelledby={`${ids.id}-label`} aria-describedby={ids.describedBy}>
            {value?.name ?? <span className="muted">{t("customers.form.notChosen")}</span>}
            {value?.archived && <span className="register-badge">{t("registers.archived")}</span>}
          </span>
          <button
            ref={openButton}
            type="button"
            data-invalid={error ? true : undefined}
            aria-describedby={ids.describedBy}
            aria-label={t(value ? "customers.form.changeField" : "customers.form.chooseField", { field: label })}
            onClick={() => {
              setOpen(true);
            }}
          >
            {t(value ? "customers.form.change" : "customers.form.choose")}
          </button>
          {value && !required && (
            <button
              type="button"
              aria-label={t("customers.form.clearField", { field: label })}
              onClick={() => {
                choose(null);
              }}
            >
              {t("customers.form.clear")}
            </button>
          )}
        </div>
      ) : (
        <>
          <div className="picker-value">
            <input
              type="search"
              value={text}
              maxLength={100}
              // The search opens on the user's click, so focus follows it.
              autoFocus
              aria-labelledby={`${ids.id}-label`}
              aria-describedby={ids.describedBy}
              placeholder={t("customers.form.searchHint")}
              onChange={(event) => {
                setText(event.target.value);
              }}
              onKeyDown={(event) => {
                // Enter would save the whole form.
                if (event.key === "Enter") event.preventDefault();
              }}
            />
            <button
              type="button"
              onClick={() => {
                setOpen(false);
              }}
            >
              {t("customers.form.cancelSearch")}
            </button>
          </div>
          {active && state.status === "error" && <span role="alert">{t("customers.form.searchFailed")}</span>}
          {active && state.status === "ok" && (
            <ul className="picker-results" aria-label={t("customers.form.results", { field: label })}>
              {state.data.length === 0 && <li className="muted">{t("customers.form.noMatch")}</li>}
              {state.data.map((row) => (
                <li key={row.id}>
                  <button
                    type="button"
                    onClick={() => {
                      choose({ id: row.id, name: row.name, archived: false });
                    }}
                  >
                    {row.name}
                    <span className="muted">{` · ${[row.city, row.country].filter(Boolean).join(", ")}`}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      <FieldMessages error={error} hint={hint} errorId={ids.errorId} hintId={ids.hintId} />
    </div>
  );
}

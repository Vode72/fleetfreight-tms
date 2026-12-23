import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { useDebouncedValue } from "../registers/useRegisterList";
import { Field } from "./FormFields";
import { useLoad } from "./useLoad";

const SEARCH_DELAY_MS = 300;

/**
 * A reference field of the order form (tilaaja, osapuolet, yhteyshenkilö, paikat): the chosen row
 * shows by name, and "Change" opens a search (`/lookups/*`). The lookups are used only when the
 * user picks a new row; the saved choice comes with the order (`OrderDetail.names`, D72).
 */
export function LookupField<T extends { id: string; name: string; archived?: boolean }>({
  path,
  rule,
  label,
  value,
  onChange,
  search,
  describe,
  minSearch = 2,
  hint,
  clearable = true,
  searchKey = "",
  createLabel,
  onCreate,
}: {
  path: string;
  rule?: string;
  label: string;
  value: T | null;
  onChange: (value: T | null) => void;
  /** Rows matching the text; throws on failure. */
  search: (text: string, signal: AbortSignal) => Promise<T[]>;
  /** Extra text after a row's name in the results and on the chosen row. */
  describe?: (row: T) => string | null;
  /** Letters before searching; 0 lists rows at once (a customer's contacts). */
  minSearch?: number;
  hint?: ReactNode;
  clearable?: boolean;
  /** Changes when `search` searches something else (e.g. another customer's contacts). */
  searchKey?: string;
  /** Offers a new row (D149): the typed text is its name, `choose` takes the saved row. */
  createLabel?: string;
  onCreate?: (text: string, choose: (row: T) => void) => void;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const query = useDebouncedValue(text.trim(), SEARCH_DELAY_MS);
  const active = open && query.length >= minSearch;

  // `search` is rebuilt on each render; `searchKey` says when it searches something else.
  const searchRef = useRef(search);
  useEffect(() => {
    searchRef.current = search;
  });
  const loader = useCallback(
    async (signal: AbortSignal): Promise<T[] | null> => (active ? searchRef.current(query, signal) : []),
    [active, query],
  );
  const { state, retry } = useLoad(`${String(active)}|${query}|${searchKey}`, loader);

  // Closing the search removes the focused element: focus returns to the button that opened it.
  const openButton = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);
  useEffect(() => {
    if (wasOpen.current && !open) openButton.current?.focus();
    wasOpen.current = open;
  }, [open]);

  const choose = (row: T | null) => {
    onChange(row);
    setOpen(false);
    setText("");
  };

  return (
    <Field path={path} rule={rule} label={label} hint={hint}>
      {(f) =>
        !open ? (
          <div className="order-lookup-value">
            <span id={f.id} role="group" tabIndex={-1} aria-labelledby={`${f.id}-label`} aria-describedby={f.describedBy}>
              {value ? (
                <>
                  {value.name}
                  {value.archived && <span className="register-badge">{t("orders.archived")}</span>}
                  {describe?.(value) && <span className="muted">{` · ${describe(value) ?? ""}`}</span>}
                </>
              ) : (
                <span className="muted">{t("orders.form.notChosen")}</span>
              )}
            </span>
            {!f.disabled && (
              <span className="order-lookup-buttons">
                <button
                  ref={openButton}
                  type="button"
                  aria-label={t(value ? "orders.form.changeLabel" : "orders.form.chooseLabel", { field: label })}
                  onClick={() => {
                    setOpen(true);
                  }}
                >
                  {value ? t("orders.form.change") : t("orders.form.choose")}
                </button>
                {value && clearable && (
                  <button
                    type="button"
                    aria-label={t("orders.form.clearLabel", { field: label })}
                    onClick={() => {
                      choose(null);
                    }}
                  >
                    {t("orders.form.clear")}
                  </button>
                )}
              </span>
            )}
          </div>
        ) : (
          <div className="order-lookup">
            <div className="order-lookup-search">
              <input
                id={f.id}
                type="search"
                value={text}
                maxLength={100}
                // The search opens on the user's click, so focus follows it.
                autoFocus
                placeholder={minSearch > 0 ? t("orders.filters.customerHint") : undefined}
                aria-describedby={f.describedBy}
                onChange={(event) => {
                  setText(event.target.value);
                }}
                onKeyDown={(event) => {
                  if (event.key === "Escape") {
                    event.preventDefault();
                    setOpen(false);
                  }
                }}
              />
              <button
                type="button"
                onClick={() => {
                  setOpen(false);
                }}
              >
                {t("orders.form.cancelSearch")}
              </button>
              {onCreate && createLabel && (
                <button
                  type="button"
                  onClick={() => {
                    onCreate(text.trim(), choose);
                  }}
                >
                  {createLabel}
                </button>
              )}
            </div>
            {active && state.status === "error" && (
              <p role="alert" className="register-error">
                {t("orders.form.lookupFailed")}{" "}
                <button type="button" onClick={retry}>
                  {t("orders.retry")}
                </button>
              </p>
            )}
            {active && state.status === "ok" && (
              <ul className="order-customer-results" aria-label={t("orders.form.resultsLabel", { field: label })}>
                {state.data.length === 0 ? (
                  <li className="muted">{t("orders.form.noMatch")}</li>
                ) : (
                  state.data.map((row) => (
                    <li key={row.id}>
                      <button
                        type="button"
                        onClick={() => {
                          choose(row);
                        }}
                      >
                        {row.name}
                        {describe?.(row) && <span className="muted">{` · ${describe(row) ?? ""}`}</span>}
                      </button>
                    </li>
                  ))
                )}
              </ul>
            )}
          </div>
        )
      }
    </Field>
  );
}

import { useCallback, useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import { useDebouncedValue } from "../registers/useRegisterList";
import { useLoad } from "./useLoad";

type CustomerLookup = components["schemas"]["CustomerLookup"];

export interface CustomerChoice {
  id: string;
  name: string;
}

const MIN_SEARCH = 2;
const SEARCH_DELAY_MS = 300;
const MAX_RESULTS = 8;

/**
 * Customer filter: search by name (`/lookups/customers`), pick one, clear it. The chosen customer
 * shows as a chip; the name travels with the id so a reload keeps the label without a lookup.
 */
export function CustomerFilter({
  value,
  onChange,
}: {
  value: CustomerChoice | null;
  onChange: (value: CustomerChoice | null) => void;
}) {
  const { t } = useTranslation();
  const inputId = useId();
  const hintId = useId();
  const [text, setText] = useState("");
  const search = useDebouncedValue(text.trim(), SEARCH_DELAY_MS);
  const active = search.length >= MIN_SEARCH && value === null;

  const loader = useCallback(
    async (signal: AbortSignal): Promise<CustomerLookup[] | null> => {
      if (!active) return [];
      const { data, error } = await api.GET("/lookups/customers", {
        params: { query: { search, limit: MAX_RESULTS } },
        signal,
      });
      if (error) throw new Error("lookup failed");
      return data.items;
    },
    [active, search],
  );
  const { state } = useLoad(`${String(active)}|${search}`, loader);

  if (value) {
    return (
      <div className="register-field">
        <span className="order-filter-label">{t("orders.filters.customer")}</span>
        <span className="order-filter-chip">
          {value.name}
          <button
            type="button"
            aria-label={t("orders.filters.clearCustomer", { name: value.name })}
            onClick={() => {
              setText("");
              onChange(null);
            }}
          >
            ×
          </button>
        </span>
      </div>
    );
  }

  return (
    <div className="register-field order-customer-filter">
      <label htmlFor={inputId}>{t("orders.filters.customer")}</label>
      <input
        id={inputId}
        type="search"
        value={text}
        maxLength={100}
        placeholder={t("orders.filters.customerHint")}
        aria-describedby={hintId}
        onChange={(event) => {
          setText(event.target.value);
        }}
      />
      <span id={hintId} className="visually-hidden">
        {t("orders.filters.customerHint")}
      </span>
      {active && state.status === "ok" && (
        <ul className="order-customer-results" aria-label={t("orders.filters.customer")}>
          {state.data.length === 0 ? (
            <li className="muted">{t("orders.filters.customerNoMatch")}</li>
          ) : (
            state.data.map((customer) => (
              <li key={customer.id}>
                <button
                  type="button"
                  onClick={() => {
                    onChange({ id: customer.id, name: customer.name });
                  }}
                >
                  {customer.name}
                  {customer.city ? <span className="muted">{` · ${customer.city}, ${customer.country}`}</span> : null}
                </button>
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  );
}

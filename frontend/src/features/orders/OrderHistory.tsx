import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import { entityLabel, fieldLabel } from "./labels";
import { useLoad } from "./useLoad";

type OrderDetail = components["schemas"]["OrderDetail"];
type HistoryPage = components["schemas"]["HistoryPage"];
type HistoryEntry = components["schemas"]["HistoryEntry"];

const PAGE = 20;
/** The API's largest page (domain/listing.MAX_LIMIT). */
const MAX_LIMIT = 200;

/**
 * Muutoshistoria (D129): one group per save, newest first. Field names use the order view's
 * labels; values are formatted, not interpreted (an id of a row the order names shows its name).
 */
export function OrderHistory({ order }: { order: OrderDetail }) {
  const { t, i18n } = useTranslation();
  const [pages, setPages] = useState(1);
  const limit = Math.min(PAGE * pages, MAX_LIMIT);

  const loader = useCallback(
    async (signal: AbortSignal): Promise<HistoryPage | null> => {
      const { data, response } = await api.GET("/orders/{order_id}/history", {
        params: { path: { order_id: order.id }, query: { limit, offset: 0 } },
        signal,
      });
      if (response.status === 404) return null;
      if (!data) throw new Error("history failed");
      return data;
    },
    [order.id, limit],
  );
  // updated_at in the key reloads the history after the order changes.
  const { state, retry } = useLoad(`${order.id}|${order.updated_at}|${String(limit)}`, loader);

  const knownNames = useMemo(() => {
    const map = new Map<string, string>();
    for (const ref of Object.values(order.names)) if (ref) map.set(ref.id, ref.name);
    return map;
  }, [order.names]);

  const value = (raw: unknown): string => {
    if (raw === null || raw === undefined || raw === "") return t("orders.detail.history.empty_value");
    if (typeof raw === "boolean") return raw ? t("orders.detail.yes") : t("orders.detail.no");
    if (typeof raw === "string") return knownNames.get(raw) ?? raw;
    if (typeof raw === "number") return String(raw);
    return JSON.stringify(raw);
  };

  const describe = (entry: HistoryEntry): string => {
    const entity = entityLabel(t, entry.entity_type);
    if (entry.action === "create") return t("orders.detail.history.created", { entity });
    if (entry.action === "delete") return t("orders.detail.history.deleted", { entity });
    const field = entry.field ? fieldLabel(t, entry.field) : entity;
    const prefix = entry.entity_type === "order" ? field : `${entity}: ${field}`;
    return t("orders.detail.history.changed", { field: prefix, old: value(entry.old_value), new: value(entry.new_value) });
  };

  if (state.status === "loading")
    return (
      <p role="status" className="muted">
        {t("orders.detail.history.loading")}
      </p>
    );
  if (state.status === "error")
    return (
      <div role="alert" className="register-error">
        <span>{t("orders.detail.history.error")}</span>
        <button type="button" onClick={retry}>
          {t("orders.retry")}
        </button>
      </div>
    );
  if (state.data.items.length === 0) return <p className="muted">{t("orders.detail.history.empty")}</p>;

  const dateTime = new Intl.DateTimeFormat(i18n.language, { dateStyle: "short", timeStyle: "medium" });
  return (
    <>
      <ol className="order-history">
        {state.data.items.map((group) => (
          <li key={group.request_id}>
            <p className="order-history-head">
              <time dateTime={group.changed_at}>{dateTime.format(new Date(group.changed_at))}</time>
              {" · "}
              {group.changed_by_email ?? t("orders.detail.history.system")}
            </p>
            <ul>
              {group.entries.map((entry, index) => (
                <li key={`${entry.entity_id}-${entry.field ?? entry.action}-${String(index)}`}>{describe(entry)}</li>
              ))}
            </ul>
          </li>
        ))}
      </ol>
      {state.data.total > state.data.items.length && limit < MAX_LIMIT && (
        <button
          type="button"
          onClick={() => {
            setPages((n) => n + 1);
          }}
        >
          {t("orders.detail.history.more")}
        </button>
      )}
    </>
  );
}

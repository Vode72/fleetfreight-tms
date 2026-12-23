import { useCallback } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import { useLoad } from "./useLoad";

/**
 * The orderer's internal note, read-only beside the order form (D149). It stays on the customer's
 * card: it is not copied to the order and is on no printout.
 */
export function OrdererNote({ customerId }: { customerId: string }) {
  const { t } = useTranslation();
  const loader = useCallback(
    async (signal: AbortSignal) => {
      const { data } = await api.GET("/customers/{customer_id}", { params: { path: { customer_id: customerId } }, signal });
      if (!data) throw new Error("customer failed");
      return data.note_internal ?? "";
    },
    [customerId],
  );
  const { state, retry } = useLoad(customerId, loader);

  if (state.status === "error")
    return (
      <p className="order-orderer-note edit-wide" role="status">
        {t("orders.form.ordererNoteFailed")}{" "}
        <button type="button" className="order-link-button" onClick={retry}>
          {t("orders.retry")}
        </button>
      </p>
    );
  if (state.status !== "ok" || state.data === "") return null;
  return (
    <div className="order-orderer-note edit-wide" role="note" aria-label={t("orders.form.ordererNote")}>
      <span className="order-filter-label">{t("orders.form.ordererNote")}</span>
      <p>{state.data}</p>
    </div>
  );
}

import { useCallback, useContext } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import { customerOption, placeOption, type CustomerOption } from "./choices";
import { FormContext } from "./FormFields";
import { isEditable, type PlaceChoice } from "./orderForm";
import { useLoad } from "./useLoad";

/**
 * "Aiemmin tältä lähettäjältä" (D149): the shipper's latest consignee and delivery place pairs;
 * one click fills both. Only a suggestion: nothing shows when there are none or the call fails.
 */
export function EarlierConsignees({
  shipperId,
  onChoose,
}: {
  shipperId: string;
  onChoose: (consignee: CustomerOption, place: PlaceChoice) => void;
}) {
  const { t } = useTranslation();
  const { editable, busy } = useContext(FormContext);
  const loader = useCallback(
    async (signal: AbortSignal) => {
      const { data } = await api.GET("/lookups/earlier-consignees", { params: { query: { shipper_customer_id: shipperId } }, signal });
      if (!data) throw new Error("earlier consignees failed");
      return data.items;
    },
    [shipperId],
  );
  const { state } = useLoad(shipperId, loader);

  if (state.status !== "ok" || state.data.length === 0) return null;
  if (!isEditable(editable, "consignee_customer_id") || !isEditable(editable, "delivery_location_id")) return null;
  return (
    <div className="order-earlier edit-wide" role="group" aria-label={t("orders.form.earlier")}>
      <span className="order-filter-label">{t("orders.form.earlier")}</span>
      <ul>
        {state.data.map(({ consignee, delivery_location: place }) => (
          <li key={`${consignee.id}|${place.id}`}>
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                onChoose(customerOption(consignee), placeOption(place));
              }}
            >
              {consignee.name}
              {" · "}
              <span className="muted">{[place.name, place.city, place.country].filter(Boolean).join(", ")}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

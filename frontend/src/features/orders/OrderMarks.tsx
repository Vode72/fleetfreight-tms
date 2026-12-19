import { useTranslation } from "react-i18next";

import { STATUS_GROUP, type OrderStatus } from "./status";

/** Status badge in the D51 colour group of the status. */
export function StatusBadge({ status }: { status: OrderStatus }) {
  const { t } = useTranslation();
  return (
    <span className="order-chip" data-tone={`status-${STATUS_GROUP[status]}`}>
      {t(`orders.status.${status}`)}
    </span>
  );
}

/** ADR, temperature and hold marks (D130); the long name is the accessible name. */
export function OrderMarks({ adr, thermo, hold }: { adr: boolean; thermo: boolean; hold: boolean }) {
  const { t } = useTranslation();
  if (!adr && !thermo && !hold) return null;
  return (
    <span className="order-marks">
      {adr && (
        <span className="order-chip" data-tone="badge-adr" title={t("orders.marks.adrLong")}>
          <span aria-hidden="true">{t("orders.marks.adr")}</span>
          <span className="visually-hidden">{t("orders.marks.adrLong")}</span>
        </span>
      )}
      {thermo && (
        <span className="order-chip" data-tone="badge-thermo" title={t("orders.marks.thermoLong")}>
          <span aria-hidden="true">{t("orders.marks.thermo")}</span>
          <span className="visually-hidden">{t("orders.marks.thermoLong")}</span>
        </span>
      )}
      {hold && (
        <span className="order-chip" data-tone="severity-red" title={t("orders.marks.holdLong")}>
          <span aria-hidden="true">{t("orders.marks.hold")}</span>
          <span className="visually-hidden">{t("orders.marks.holdLong")}</span>
        </span>
      )}
    </span>
  );
}

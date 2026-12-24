import type { TFunction } from "i18next";

import en from "../../i18n/en.json";

type FieldKey = keyof typeof en.orders.detail.field;
type FindingKey = keyof typeof en.orders.finding;
type EntityKey = keyof typeof en.orders.detail.history.entity;
type LineFieldKey = keyof typeof en.orders.form.lineField;
type PackageTypeKey = keyof typeof en.orders.packageType;
type PlaceTypeKey = keyof typeof en.orders.form.placeType;

function has<K extends string>(table: Record<K, string>, key: string): key is K {
  return Object.hasOwn(table, key);
}

/** Field label as in the order view; an unknown field (newer backend) shows its own name. */
export function fieldLabel(t: TFunction, field: string): string {
  return has<FieldKey>(en.orders.detail.field, field) ? t(`orders.detail.field.${field}`) : field;
}

type HoldCategoryKey = keyof typeof en.orders.detail.holdCategory;

function holdCategory(t: TFunction, category: string): string {
  return has<HoldCategoryKey>(en.orders.detail.holdCategory, category) ? t(`orders.detail.holdCategory.${category}`) : category;
}

/** A customer's hold with its role on the order, "payer:credit" (D140, 21.12.2026). */
function customerHold(detail: string | null | undefined): { role: "payer" | "orderer"; category: string } | null {
  const [role, category] = (detail ?? "").split(":");
  return (role === "payer" || role === "orderer") && category ? { role, category } : null;
}

/**
 * Finding text by code; an unknown code shows the code. A customer's hold names the customer's
 * role, e.g. "Payer has a credit hold" (D140), and then needs no detail.
 */
export function findingLabel(t: TFunction, code: string, detail?: string | null): string {
  const hold = code === "customer_hold_active" ? customerHold(detail) : null;
  if (hold)
    return hold.category === "credit"
      ? t(`orders.findingDetail.creditHold.${hold.role}`)
      : t(`orders.findingDetail.hold.${hold.role}`, { category: holdCategory(t, hold.category) });
  return has<FindingKey>(en.orders.finding, code) ? t(`orders.finding.${code}`) : code;
}

/**
 * A finding's detail as text. Most details are values (a code, a field); the missing Incoterm
 * party comes as "DAP:shipper" and a deviating LDM as "5.00:8.00", said in words (D34, D140, D143).
 */
export function findingDetail(t: TFunction, code: string, detail: string | null | undefined): string | null {
  if (!detail) return null;
  if (code === "customer_hold_active" && customerHold(detail)) return null; // said in the label
  if (code === "order_hold_active") return holdCategory(t, detail);
  if (code === "payer_customer_inactive" && detail === "archived") return t("orders.findingDetail.customerArchived");
  if (code === "payer_orderer_check") return t("orders.findingDetail.seaRule", { term: detail });
  if (code === "payer_manual_required") {
    const [term, party] = detail.split(":");
    if (term && (party === "shipper" || party === "consignee"))
      return t("orders.findingDetail.payerPartyMissing", { term, party: fieldLabel(t, `${party}_customer_id`).toLocaleLowerCase() });
  }
  if (code === "line_ldm_deviates") {
    const [declared, computed] = detail.split(":").map(Number);
    if (declared !== undefined && computed !== undefined) return t("orders.findingDetail.ldmDeviates", { declared, computed });
  }
  return detail;
}

export function entityLabel(t: TFunction, entity: string): string {
  return has<EntityKey>(en.orders.detail.history.entity, entity) ? t(`orders.detail.history.entity.${entity}`) : entity;
}

/** A location's type (terminal, port…); an unknown type shows nothing rather than a code. */
export function placeTypeLabel(t: TFunction, type: string | undefined): string | null {
  return type && has<PlaceTypeKey>(en.orders.form.placeType, type) ? t(`orders.form.placeType.${type}`) : null;
}

/** A package type of the list (D149), or an old free text as it is. */
export function packageTypeLabel(t: TFunction, value: string): string {
  return has<PackageTypeKey>(en.orders.packageType, value) ? t(`orders.packageType.${value}`) : value;
}

/** A line field's label in the line editor, where it says what the value covers (D136). */
export function lineFieldLabel(t: TFunction, field: string): string {
  return has<LineFieldKey>(en.orders.form.lineField, field) ? t(`orders.form.lineField.${field}`) : fieldLabel(t, field);
}

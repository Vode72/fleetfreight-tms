import type { TFunction } from "i18next";

import en from "../../i18n/en.json";

type FieldKey = keyof typeof en.orders.detail.field;
type FindingKey = keyof typeof en.orders.finding;
type EntityKey = keyof typeof en.orders.detail.history.entity;
type LineFieldKey = keyof typeof en.orders.form.lineField;
type PlaceTypeKey = keyof typeof en.orders.form.placeType;

function has<K extends string>(table: Record<K, string>, key: string): key is K {
  return Object.hasOwn(table, key);
}

/** Field label as in the order view; an unknown field (newer backend) shows its own name. */
export function fieldLabel(t: TFunction, field: string): string {
  return has<FieldKey>(en.orders.detail.field, field) ? t(`orders.detail.field.${field}`) : field;
}

/** Finding text by code; an unknown code shows the code. */
export function findingLabel(t: TFunction, code: string): string {
  return has<FindingKey>(en.orders.finding, code) ? t(`orders.finding.${code}`) : code;
}

/**
 * A finding's detail as text. Most details are values (a code, a field); the missing Incoterm
 * party comes as "DAP:shipper" and is said in words (D34, D140).
 */
export function findingDetail(t: TFunction, code: string, detail: string | null | undefined): string | null {
  if (!detail) return null;
  if (code === "payer_manual_required") {
    const [term, party] = detail.split(":");
    if (term && (party === "shipper" || party === "consignee"))
      return t("orders.findingDetail.payerPartyMissing", { term, party: fieldLabel(t, `${party}_customer_id`).toLocaleLowerCase() });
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

/** A line field's label in the line editor, where it says what the value covers (D136). */
export function lineFieldLabel(t: TFunction, field: string): string {
  return has<LineFieldKey>(en.orders.form.lineField, field) ? t(`orders.form.lineField.${field}`) : fieldLabel(t, field);
}

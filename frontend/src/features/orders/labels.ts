import type { TFunction } from "i18next";

import en from "../../i18n/en.json";

type FieldKey = keyof typeof en.orders.detail.field;
type FindingKey = keyof typeof en.orders.finding;
type EntityKey = keyof typeof en.orders.detail.history.entity;
type PayerWarningKey = keyof typeof en.orders.payerWarning;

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

export function entityLabel(t: TFunction, entity: string): string {
  return has<EntityKey>(en.orders.detail.history.entity, entity) ? t(`orders.detail.history.entity.${entity}`) : entity;
}

export function payerWarningLabel(t: TFunction, warning: string): string {
  return has<PayerWarningKey>(en.orders.payerWarning, warning) ? t(`orders.payerWarning.${warning}`) : warning;
}

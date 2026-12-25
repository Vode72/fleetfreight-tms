/**
 * Shared helpers for the register forms: number fields as text, field errors and the server's
 * error answers. Dimensions and temperatures travel as decimal strings, as in the lists; they are
 * compared here only to catch obvious mistakes before saving (never money, CLAUDE.md rule 3).
 */

import type en from "../../i18n/en.json";

/** Translation key of a register error message. */
export type ErrorKey = `registers.errors.${keyof (typeof en)["registers"]["errors"]}`;

/** Field name → translation key of its error. */
export type FieldErrors = Partial<Record<string, ErrorKey>>;

const DECIMAL_RE = /^-?\d+(\.\d+)?$/;
const INTEGER_RE = /^\d+$/;

/** "6,20 " → "6.20" (Finnish users type a comma); empty → null. */
export function normalizeDecimal(text: string): string | null {
  const value = text.trim().replace(",", ".");
  return value === "" ? null : value;
}

export function isDecimal(value: string, decimals: number): boolean {
  if (!DECIMAL_RE.test(value)) return false;
  const fraction = value.split(".")[1];
  return (fraction?.length ?? 0) <= decimals;
}

export function parseInteger(text: string): number | null {
  const value = text.trim().replace(/\s/g, "");
  return INTEGER_RE.test(value) ? Number(value) : null;
}

/** The API's decimal string or number back into an input value. */
export function decimalText(value: string | number | null | undefined): string {
  return value === null || value === undefined ? "" : String(value);
}

export function integerText(value: number | null | undefined): string {
  return value === null || value === undefined ? "" : String(value);
}

/** Error codes the API sends for 409 answers, mapped to translation keys. */
const CONFLICTS: Partial<Record<string, ErrorKey>> = {
  registration_taken: "registers.errors.registrationTaken",
  name_taken: "registers.errors.nameTaken",
  name_taken_archived: "registers.errors.nameTakenArchived",
  departments_changed: "registers.errors.departmentsChanged",
  fixed_body_active: "registers.errors.fixedBodyActive",
  truck_archived: "registers.errors.truckArchived",
  row_archived: "registers.errors.rowArchived",
  carrier_archived: "registers.errors.carrierArchived",
  linehaul_active: "registers.errors.linehaulActive",
  thermo_linehaul_active: "registers.errors.thermoLinehaulActive",
  truck_has_body: "registers.errors.truckHasBody",
  thermo_structure: "registers.errors.thermoStructure",
  customer_archived: "registers.errors.customerArchived",
  own_company: "registers.errors.ownCompany",
  subject_archived: "registers.errors.subjectArchived",
};

/** Rule refusals that span tables (422 with a code) and the field they belong to. */
const RULES: Partial<Record<string, { message: ErrorKey; field: string }>> = {
  carrier_inactive: { message: "registers.errors.carrierInactive", field: "carrier_id" },
  home_invalid: { message: "registers.errors.homeInvalid", field: "home_location_id" },
  fixed_body_host: { message: "registers.errors.fixedBodyHost", field: "type" },
  truck_inactive: { message: "registers.errors.truckInactive", field: "truck_id" },
  department_inactive: { message: "registers.errors.departmentInactive", field: "default_department_id" },
  invoice_customer_inactive: { message: "registers.errors.customerInactive", field: "invoice_customer_id" },
  invoice_customer_self: { message: "registers.errors.invoiceSelf", field: "invoice_customer_id" },
  invoice_customer_own_company: { message: "registers.errors.invoiceOwnCompany", field: "invoice_customer_id" },
  invoice_customer_is_own_company: { message: "registers.errors.invoiceIsOwnCompany", field: "invoice_customer_id" },
  customer_inactive: { message: "registers.errors.customerInactive", field: "customer_id" },
};

/** The API's own error types of single fields; the rules are the backend's, only the texts are here. */
const FIELD_TYPES: Partial<Record<string, ErrorKey>> = {
  missing: "registers.errors.required",
  required: "registers.errors.required",
  uuid_parsing: "registers.errors.required",
  postal_code: "registers.errors.postalCodeFi",
  time_zone: "registers.errors.timeZone",
  vat_id: "registers.errors.vatId",
  eori: "registers.errors.eori",
  phone: "registers.errors.phone",
  email: "registers.errors.email",
};

/** Error types of a combination, shown on the field where it is put right. */
const COMBINATIONS: Partial<Record<string, { message: ErrorKey; field: string }>> = {
  coordinates_pair: { message: "registers.errors.coordinatesPair", field: "latitude" },
  billing_address: { message: "registers.errors.billingAddress", field: "billing_street" },
  dock_and_tail_lift: { message: "registers.errors.dockAndTailLift", field: "tail_lift_required" },
};

export interface SaveFailure {
  /** Translation key of the message shown above the form. */
  message: ErrorKey;
  /** Field-level errors (translation keys) when the server named the field. */
  fields: FieldErrors;
}

/** Turns an error answer into messages. Server texts are English, so only codes are shown. */
export function saveFailure(status: number, body: unknown): SaveFailure {
  const detail = (body as { detail?: unknown } | null)?.detail;
  const conflict = typeof detail === "string" ? CONFLICTS[detail] : undefined;
  if (status === 409 && conflict) {
    const message = conflict;
    const field =
      detail === "registration_taken"
        ? "registration"
        : detail === "name_taken" || detail === "name_taken_archived"
          ? "name"
          : detail === "thermo_linehaul_active"
            ? "cold_storage"
            : detail === "truck_has_body"
              ? "truck_id"
              : null;
    return { message, fields: field ? { [field]: message } : {} };
  }
  if (status === 403) return { message: "registers.errors.forbidden", fields: {} };
  if (status === 404) return { message: "registers.errors.notFound", fields: {} };
  const rule = typeof detail === "string" ? RULES[detail] : undefined;
  if (status === 422 && rule) return { message: rule.message, fields: { [rule.field]: rule.message } };
  if (status === 422) {
    const fields: FieldErrors = {};
    if (Array.isArray(detail)) {
      for (const item of detail as { loc?: unknown[]; type?: string }[]) {
        const combination = COMBINATIONS[item.type ?? ""];
        if (combination) {
          fields[combination.field] = combination.message;
          continue;
        }
        const name = item.loc?.at(-1);
        if (typeof name !== "string" || name === "body") continue;
        const country = name === "country" || name === "billing_country";
        fields[name] =
          FIELD_TYPES[item.type ?? ""] ?? (country ? "registers.errors.country" : "registers.errors.invalid");
      }
    }
    return { message: "registers.errors.rejected", fields };
  }
  return { message: "registers.errors.saveFailed", fields: {} };
}

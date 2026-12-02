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
  fixed_body_active: "registers.errors.fixedBodyActive",
  truck_archived: "registers.errors.truckArchived",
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
    const field = detail === "registration_taken" ? "registration" : detail === "name_taken" ? "name" : null;
    return { message, fields: field ? { [field]: message } : {} };
  }
  if (status === 403) return { message: "registers.errors.forbidden", fields: {} };
  if (status === 404) return { message: "registers.errors.notFound", fields: {} };
  if (status === 422) {
    const fields: FieldErrors = {};
    if (Array.isArray(detail)) {
      for (const item of detail as { loc?: unknown[] }[]) {
        const name = item.loc?.at(-1);
        if (typeof name === "string" && name !== "body") fields[name] = "registers.errors.invalid";
      }
    }
    return { message: "registers.errors.rejected", fields };
  }
  return { message: "registers.errors.saveFailed", fields: {} };
}

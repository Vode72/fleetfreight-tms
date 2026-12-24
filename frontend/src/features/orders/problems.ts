import type { Finding } from "./orderForm";

/**
 * What a refused order request means, read from the API's error body (`detail`), so the page can
 * say it in plain words (D138: 409 and 422). The body is `{"detail": ...}` where `detail` is a code
 * string, an object with a `code`, or FastAPI's list of input errors.
 */
export type Problem =
  | { kind: "stale" }
  | { kind: "not_editable"; fields: string[]; allowed: string[] }
  | { kind: "not_deletable" }
  | { kind: "deletion_blocked"; blocks: string[] }
  | { kind: "forbidden_transition"; current: string; target: string }
  | { kind: "new_warnings"; findings: Finding[] }
  | { kind: "reason_required" }
  | { kind: "department_unchanged" }
  | { kind: "validation_failed"; findings: Finding[] }
  | { kind: "reference"; code: string; field: string }
  | { kind: "invalid_input"; fields: string[] }
  | { kind: "forbidden" }
  | { kind: "not_found" }
  | { kind: "failed" };

/** The reference codes of 422 (app/orders/router.py). */
export const REFERENCE_CODES = [
  "customer_invalid",
  "party_invalid",
  "contact_invalid",
  "location_invalid",
  "line_reference_invalid",
  "department_invalid",
] as const;

const isRecord = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);
const strings = (value: unknown): string[] => (Array.isArray(value) ? value.filter((x): x is string => typeof x === "string") : []);

function isFinding(value: unknown): value is Finding {
  return isRecord(value) && typeof value.code === "string" && typeof value.severity === "string";
}

/** `["body", "lines", 0, "weight_kg"]` → `lines[0].weight_kg` (the findings' path form). */
function pathOf(loc: unknown): string | null {
  if (!Array.isArray(loc)) return null;
  let path = "";
  for (const part of loc.slice(loc[0] === "body" ? 1 : 0)) {
    if (typeof part === "number") path += `[${String(part)}]`;
    else if (typeof part === "string") path += path === "" ? part : `.${part}`;
  }
  return path || null;
}

export function problemOf(status: number, body: unknown): Problem {
  const detail = isRecord(body) ? body.detail : undefined;
  const code = typeof detail === "string" ? detail : isRecord(detail) && typeof detail.code === "string" ? detail.code : null;

  if (status === 403) return { kind: "forbidden" };
  if (status === 404) return { kind: "not_found" };
  if (status === 409) {
    if (code === "stale") return { kind: "stale" };
    if (code === "not_editable" && isRecord(detail))
      return { kind: "not_editable", fields: strings(detail.fields), allowed: strings(detail.allowed_fields) };
    if (code === "not_deletable") return { kind: "not_deletable" };
    if (code === "deletion_blocked" && isRecord(detail)) return { kind: "deletion_blocked", blocks: strings(detail.blocks) };
    if (code === "new_warnings" && isRecord(detail) && Array.isArray(detail.findings))
      return { kind: "new_warnings", findings: detail.findings.filter(isFinding) };
    if (code === "forbidden_transition" && isRecord(detail))
      return { kind: "forbidden_transition", current: String(detail.current), target: String(detail.target) };
  }
  if (status === 422) {
    if (code === "reason_required") return { kind: "reason_required" };
    if (code === "department_unchanged") return { kind: "department_unchanged" };
    if (code === "validation_failed" && isRecord(detail) && Array.isArray(detail.findings))
      return { kind: "validation_failed", findings: detail.findings.filter(isFinding) };
    if (code && isRecord(detail) && typeof detail.field === "string") return { kind: "reference", code, field: detail.field };
    if (Array.isArray(detail)) {
      const fields = detail
        .map((item) => (isRecord(item) ? pathOf(item.loc) : null))
        .filter((x): x is string => x !== null);
      return { kind: "invalid_input", fields: [...new Set(fields)] };
    }
  }
  return { kind: "failed" };
}

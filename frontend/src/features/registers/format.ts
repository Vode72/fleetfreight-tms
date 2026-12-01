/**
 * Display formatting for register values. The API sends dimensions and temperatures as decimal
 * strings (no precision lost in transport); here they are only formatted for reading, never
 * used in calculations. Money is not formatted here (CLAUDE.md, rule 3).
 */

/** Decimal string → localised text with the decimals the API sent, e.g. "13.60" → "13,60" (fi). */
export function formatDecimal(value: string | null | undefined, language: string): string | null {
  if (value === null || value === undefined || value === "") return null;
  const decimals = value.includes(".") ? (value.split(".")[1]?.length ?? 0) : 0;
  const number = Number(value);
  if (!Number.isFinite(number)) return value;
  return new Intl.NumberFormat(language, {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(number);
}

/** Whole number with locale grouping, e.g. 39000 → "39 000" (fi). */
export function formatInteger(value: number | null | undefined, language: string): string | null {
  if (value === null || value === undefined) return null;
  return new Intl.NumberFormat(language, { maximumFractionDigits: 0 }).format(value);
}

/** Temperature range "2,0 … 6,0"; a single bound is shown alone. */
export function formatRange(min: string | null, max: string | null, language: string): string | null {
  const low = formatDecimal(min, language);
  const high = formatDecimal(max, language);
  if (low !== null && high !== null) return `${low} … ${high}`;
  return low ?? high;
}

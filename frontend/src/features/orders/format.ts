import type { components } from "../../api/schema";
import { formatDecimal } from "../registers/format";

type Window = components["schemas"]["WindowOut"];

/**
 * Order display formatting. Windows are local dates and clock times at the location (D80),
 * so they are shown as given and never converted to the browser's time zone.
 */

/** `YYYY-MM-DD` → localised day and month (year only when not the current year), no time zone shift. */
export function formatDate(iso: string, language: string, now: Date = new Date()): string {
  const [year, month, day] = iso.split("-").map(Number);
  if (year === undefined || month === undefined || day === undefined) return iso;
  const date = new Date(year, month - 1, day);
  return new Intl.DateTimeFormat(language, {
    day: "numeric",
    month: "numeric",
    ...(year === now.getFullYear() ? {} : { year: "numeric" }),
  }).format(date);
}

/** `HH:MM:SS` → `HH:MM`. */
export function formatTime(value: string): string {
  return value.slice(0, 5);
}

function point(date: string | null, time: string | null, language: string, now: Date): string | null {
  if (!date) return time ? formatTime(time) : null;
  const day = formatDate(date, language, now);
  return time ? `${day} ${formatTime(time)}` : day;
}

/**
 * A window as one line: "15.12. 06:00–12:00" on one day, "15.12. 06:00 – 16.12. 12:00" across
 * days, or the single end that is set. Null when nothing is set.
 */
export function formatWindow(window: Window, language: string, now: Date = new Date()): string | null {
  const { earliest_date, earliest_time, latest_date, latest_time } = window;
  const sameDay = earliest_date !== null && earliest_date === latest_date;
  if (sameDay && earliest_time && latest_time) {
    if (earliest_time === latest_time) return point(earliest_date, earliest_time, language, now);
    return `${formatDate(earliest_date, language, now)} ${formatTime(earliest_time)}–${formatTime(latest_time)}`;
  }
  if (sameDay && !earliest_time && !latest_time) return formatDate(earliest_date, language, now);
  const from = point(earliest_date, earliest_time, language, now);
  const to = point(latest_date, latest_time, language, now);
  if (from && to) return `${from} – ${to}`;
  return from ?? to;
}

/** Kilos for a list: "5 000" when they are whole, else with the decimals the API sent. */
export function formatKilos(value: string | null, language: string): string | null {
  return formatDecimal(value?.replace(/\.0+$/, ""), language);
}

/** A place as "Name, City, CC" from whichever parts are known. */
export function formatPlace(parts: { name: string | null; city: string | null; country: string | null }): string | null {
  const text = [parts.name, parts.city, parts.country].filter(Boolean).join(", ");
  return text || null;
}

import { useCallback, useEffect, useState } from "react";

import { api } from "../../api/client";
import type { components } from "../../api/schema";

export type ParkingItem = components["schemas"]["ParkingItem"];
export type ParkingSearchResult = components["schemas"]["ParkingSearchResult"];
export type ParkingService = components["schemas"]["ParkingService"];
export type CertificationLevel = components["schemas"]["ParkingCertificationLevel"];

export const SERVICES: readonly ParkingService[] = [
  "shower",
  "toilet",
  "restaurant",
  "fuel",
  "accommodation",
  "security_staff",
];
/** Weakest first (D114: "at least" a level). */
export const EU_SSPA_LEVELS: readonly CertificationLevel[] = ["bronze", "silver", "gold", "platinum"];
/** TAPA PSR: level 3 is the baseline, level 1 the highest. */
export const TAPA_PSR_LEVELS: readonly CertificationLevel[] = ["level_3", "level_2", "level_1"];
/** Countries of the project's road network (D84). */
export const COUNTRIES: readonly string[] = [
  "FI", "SE", "NO", "DK", "EE", "LV", "LT", "PL", "DE", "NL", "BE", "FR", "ES", "IT",
];
export const RADII_KM: readonly number[] = [25, 50, 100, 200, 500];
/** The map shows every match, so one large page; the backend caps it at 200. */
export const SEARCH_LIMIT = 200;
const SEARCH_TIMEOUT_MS = 10_000;

export interface SearchPoint {
  /** Decimal strings with 4 decimals (about 10 m), sent as they are. */
  lat: string;
  lon: string;
  radiusKm: number;
}

export interface ParkingFilters {
  euSspaMin: CertificationLevel | "";
  tapaPsrMin: CertificationLevel | "";
  services: ParkingService[];
  minReeferPlugs: string;
  minSpaces: string;
  trailerDrop: boolean;
  adr: boolean;
  bookable: boolean;
  country: string;
  on: string;
  onUntil: string;
  point: SearchPoint | null;
}

export const EMPTY_FILTERS: ParkingFilters = {
  euSspaMin: "",
  tapaPsrMin: "",
  services: [],
  minReeferPlugs: "",
  minSpaces: "",
  trailerDrop: false,
  adr: false,
  bookable: false,
  country: "",
  on: "",
  onUntil: "",
  point: null,
};

function positive(value: string): number | undefined {
  const n = Number.parseInt(value, 10);
  return Number.isInteger(n) && n >= 1 ? n : undefined;
}

/** Query parameters for GET /parkings; empty filters are left out. */
export function toQuery(filters: ParkingFilters) {
  const plugs = positive(filters.minReeferPlugs);
  const spaces = positive(filters.minSpaces);
  return {
    limit: SEARCH_LIMIT,
    ...(filters.euSspaMin ? { eu_sspa_min: filters.euSspaMin } : {}),
    ...(filters.tapaPsrMin ? { tapa_psr_min: filters.tapaPsrMin } : {}),
    ...(filters.services.length ? { services: filters.services } : {}),
    ...(plugs ? { min_reefer_plugs: plugs } : {}),
    ...(spaces ? { min_spaces: spaces } : {}),
    ...(filters.trailerDrop ? { trailer_drop: true } : {}),
    ...(filters.adr ? { adr: true } : {}),
    ...(filters.bookable ? { bookable: true } : {}),
    ...(filters.country ? { country: filters.country } : {}),
    ...(filters.on ? { on: filters.on } : {}),
    ...(filters.on && filters.onUntil ? { on_until: filters.onUntil } : {}),
    ...(filters.point
      ? { lat: filters.point.lat, lon: filters.point.lon, radius_km: filters.point.radiusKm }
      : {}),
  };
}

export type SearchState =
  | { status: "loading" }
  | { status: "error" }
  | { status: "invalid" }
  | { status: "ok"; result: ParkingSearchResult };

/**
 * Searches whenever the filters change. A result is shown only for the filters it was loaded
 * for, so a slow earlier answer never replaces a newer one.
 */
export function useParkingSearch(filters: ParkingFilters): { state: SearchState; retry: () => void } {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<{ key: string; state: SearchState } | null>(null);
  const query = toQuery(filters);
  const key = JSON.stringify([query, attempt]);

  useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;
    const timer = setTimeout(() => {
      controller.abort();
    }, SEARCH_TIMEOUT_MS);
    const params = JSON.parse(key) as [ReturnType<typeof toQuery>, number];

    api
      .GET("/parkings", { params: { query: params[0] }, signal: controller.signal })
      .then(({ data, response }) => {
        if (cancelled) return;
        let state: SearchState;
        if (data) state = { status: "ok", result: data };
        else if (response.status === 422) state = { status: "invalid" };
        else state = { status: "error" };
        setResult({ key, state });
      })
      .catch(() => {
        if (!cancelled) setResult({ key, state: { status: "error" } });
      })
      .finally(() => {
        clearTimeout(timer);
      });

    return () => {
      cancelled = true;
      clearTimeout(timer);
      controller.abort();
    };
  }, [key]);

  const retry = useCallback(() => {
    setAttempt((n) => n + 1);
  }, []);

  return { state: result?.key === key ? result.state : { status: "loading" }, retry };
}

/**
 * Money as the API sent it (a decimal string), only the decimal mark localised: no float
 * conversion (CLAUDE.md, rule 3). "25.00" → "25,00" (fi).
 */
export function formatMoney(value: string, currency: string, language: string): string {
  const mark =
    new Intl.NumberFormat(language).formatToParts(1.5).find((p) => p.type === "decimal")?.value ?? ".";
  return `${value.replace(".", mark)} ${currency}`;
}

import { useEffect, useRef } from "react";

import { api } from "../../api/client";

export function countryCode(value: string): string {
  return value.trim().toUpperCase();
}

/**
 * Suggests the time zone of the country (D148) when `country` changes to a new one. The caller
 * passes null once the user has set the time zone by hand; an empty answer means the user chooses.
 */
export function useSuggestedTimeZone(country: string | null, onSuggest: (timezone: string) => void) {
  const suggest = useRef(onSuggest);
  useEffect(() => {
    suggest.current = onSuggest;
  });
  useEffect(() => {
    if (!country || !/^[A-Z]{2}$/.test(country)) return;
    const controller = new AbortController();
    api
      .GET("/lookups/time-zone", { params: { query: { country } }, signal: controller.signal })
      .then(({ data }) => {
        if (data && !controller.signal.aborted) suggest.current(data.timezone ?? "");
      })
      .catch(() => {
        // Only a suggestion: without it the user types the time zone.
      });
    return () => {
      controller.abort();
    };
  }, [country]);
}

import { useCallback, useEffect, useState } from "react";

/** Abort the request if the backend does not answer within this time (as the register lists). */
const LOAD_TIMEOUT_MS = 10_000;

export type LoadState<T> = { status: "loading" } | { status: "error"; notFound: boolean } | { status: "ok"; data: T };

/** A loader answers the data, `null` for 404, or throws (any other failure). */
export type Loader<T> = (signal: AbortSignal) => Promise<T | null>;

interface Result<T> {
  key: string;
  data?: T;
  notFound?: boolean;
}

/**
 * Loads whenever `key` changes; `loader` must change exactly when `key` does. A result is shown
 * only for the key it was loaded for, so a slow earlier answer never replaces a newer one.
 */
export function useLoad<T>(key: string, loader: Loader<T>): { state: LoadState<T>; retry: () => void } {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<Result<T> | null>(null);
  const requestKey = `${key}#${String(attempt)}`;

  useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;
    const timer = setTimeout(() => {
      controller.abort();
    }, LOAD_TIMEOUT_MS);
    loader(controller.signal)
      .then((data) => {
        if (!cancelled) setResult(data === null ? { key: requestKey, notFound: true } : { key: requestKey, data });
      })
      .catch(() => {
        if (!cancelled) setResult({ key: requestKey });
      })
      .finally(() => {
        clearTimeout(timer);
      });
    return () => {
      cancelled = true;
      clearTimeout(timer);
      controller.abort();
    };
  }, [loader, requestKey]);

  const retry = useCallback(() => {
    setAttempt((n) => n + 1);
  }, []);

  let state: LoadState<T>;
  if (result?.key !== requestKey) state = { status: "loading" };
  else if (result.data !== undefined) state = { status: "ok", data: result.data };
  else state = { status: "error", notFound: result.notFound ?? false };
  return { state, retry };
}

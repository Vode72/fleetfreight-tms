import { useCallback, useEffect, useState } from "react";

/** One page of a register list, as every list endpoint returns it. */
export interface RegisterPage<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

/** Query parameters shared by every register list. */
export interface BaseQuery {
  search?: string;
  include_archived: boolean;
  limit: number;
  offset: number;
}

export type FetchPage<T> = (query: BaseQuery, signal: AbortSignal) => Promise<RegisterPage<T> | undefined>;

export type ListState<T> =
  | { status: "loading" }
  | { status: "error" }
  | { status: "ok"; page: RegisterPage<T> };

interface Result<T> {
  key: string;
  page?: RegisterPage<T>;
}

/** Abort the request if the backend does not answer within this time. */
const LIST_TIMEOUT_MS = 10_000;

/**
 * Loads one page whenever the query changes. `filterKey` must change exactly when `fetchPage`
 * changes (the caller's own filters). A result is shown only for the query it was loaded for,
 * so a slow earlier answer never replaces a newer one.
 */
export function useRegisterList<T>(
  fetchPage: FetchPage<T>,
  filterKey: string,
  query: BaseQuery,
  /** Changing this reloads the same page (e.g. after a row was saved or archived). */
  refreshKey = 0,
): { state: ListState<T>; retry: () => void } {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<Result<T> | null>(null);
  const { search, include_archived, limit, offset } = query;
  const requestKey = JSON.stringify([filterKey, search ?? "", include_archived, limit, offset, attempt, refreshKey]);

  useEffect(() => {
    // One controller for both cancel and timeout: AbortSignal.any needs newer browsers than the
    // phones and tablets D81 targets (e.g. Safari before 17.4).
    const controller = new AbortController();
    let cancelled = false;
    const timer = setTimeout(() => {
      controller.abort();
    }, LIST_TIMEOUT_MS);
    const params: BaseQuery = { include_archived, limit, offset, ...(search ? { search } : {}) };

    fetchPage(params, controller.signal)
      .then((page) => {
        if (!cancelled) setResult({ key: requestKey, page });
      })
      .catch(() => {
        // A timeout lands here too and is shown as an error with "Try again".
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
  }, [fetchPage, requestKey, search, include_archived, limit, offset]);

  const retry = useCallback(() => {
    setAttempt((n) => n + 1);
  }, []);

  let state: ListState<T>;
  if (result?.key !== requestKey) state = { status: "loading" };
  else if (result.page) state = { status: "ok", page: result.page };
  else state = { status: "error" };

  return { state, retry };
}

/** The value after it has stayed unchanged for `delayMs` (search as you type without a request per key). */
export function useDebouncedValue<T>(value: T, delayMs: number): T {
  const [debounced, setDebounced] = useState(value);

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebounced(value);
    }, delayMs);
    return () => {
      clearTimeout(timer);
    };
  }, [value, delayMs]);

  return debounced;
}

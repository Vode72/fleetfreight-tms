import { useEffect, useState } from "react";

import type { components } from "../../api/schema";
import { saveFailure, type ErrorKey, type FieldErrors } from "../registers/editing";

export type DuplicateProblem = components["schemas"]["DuplicateProblem"];

interface Answer {
  data?: unknown;
  error?: unknown;
  response: Response;
}

function duplicateProblem(status: number, error: unknown): DuplicateProblem | null {
  const detail = (error as { detail?: unknown } | null | undefined)?.detail;
  if (status !== 409 || typeof detail !== "object" || detail === null || !("code" in detail)) return null;
  return detail as DuplicateProblem;
}

/** The ids a "save anyway" covers: exactly the rows that were shown (D148). */
export function shownIds(problem: DuplicateProblem): string[] {
  return [...problem.customers, ...problem.sites].map((row) => row.id);
}

/**
 * The state of a customer or site form: loading, saving, the server's field errors and its
 * duplicates. The rules are the backend's; the form only shows its answers.
 */
export function usePartyForm<V extends object, D>({
  id,
  empty,
  load,
  fromDetail,
  save,
  onSaved,
}: {
  id: string | null;
  empty: V;
  load: (id: string, signal: AbortSignal) => Promise<D | undefined>;
  fromDetail: (detail: D) => V;
  /** Sends the form; an answer of field errors stops a value that is no number before sending. */
  save: (values: V, saved: V | null, accepted: string[]) => Promise<Answer | FieldErrors>;
  /** Gets the saved row as the API answered it. */
  onSaved: (row: D) => void;
}) {
  const [values, setValues] = useState<V>(empty);
  const [detail, setDetail] = useState<D | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<ErrorKey | null>(null);
  const [problem, setProblem] = useState<DuplicateProblem | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!id) return;
    const controller = new AbortController();
    load(id, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        if (!data) {
          setLoadFailed(true);
          return;
        }
        setDetail(data);
        setValues(fromDetail(data));
      })
      .catch(() => {
        if (!controller.signal.aborted) setLoadFailed(true);
      });
    return () => {
      controller.abort();
    };
    // The panel is mounted anew for each row; `load` and `fromDetail` are plain functions.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  const set = (change: Partial<V>) => {
    setValues((old) => ({ ...old, ...change }));
    // The shown duplicates were for the old values: the next save looks again.
    setProblem(null);
  };

  const submit = async (accepted: string[] = []) => {
    setBusy(true);
    setFormError(null);
    setErrors({});
    try {
      const answer = await save(values, detail && fromDetail(detail), accepted);
      if (!("response" in answer) || !(answer.response instanceof Response)) {
        setErrors(answer as FieldErrors);
        setFormError("registers.errors.checkFields");
      } else if (answer.data !== undefined) {
        onSaved(answer.data as D);
        return;
      } else {
        const found = duplicateProblem(answer.response.status, answer.error);
        setProblem(found);
        if (!found) {
          const failure = saveFailure(answer.response.status, answer.error);
          setErrors(failure.fields);
          setFormError(
            answer.response.status === 422 && Object.keys(failure.fields).length > 0
              ? "registers.errors.checkFields"
              : failure.message,
          );
        }
      }
    } catch {
      setFormError("registers.errors.saveFailed");
    }
    setBusy(false);
  };

  return { values, set, detail, ready: id === null || detail !== null, loadFailed, errors, formError, problem, busy, submit };
}

/** The fields whose value differs from the saved row: an edit sends only these. */
export function changedFields<B extends object>(body: B, saved: B): Partial<B> {
  return Object.fromEntries(
    Object.entries(body).filter(([key, value]) => value !== saved[key as keyof B]),
  ) as Partial<B>;
}

export function orNull(text: string): string | null {
  return text.trim() || null;
}

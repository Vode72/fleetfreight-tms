import { useEffect, useId, useRef } from "react";
import { useTranslation } from "react-i18next";

import type { components } from "../../api/schema";
import { useCanArchive } from "../registers/ArchiveDialog";
import { shownIds, type DuplicateProblem } from "./usePartyForm";

type DuplicateItem = components["schemas"]["DuplicateItem"];
export type PartyKind = "customers" | "sites";

export type UseError = "failed" | "customerArchived";

export interface DuplicateActions {
  /** Leave the form and open the existing row. */
  onUse: (kind: PartyKind, row: DuplicateItem) => void;
  /** Leave the form and ask to restore the archived row. */
  onRestore: (kind: PartyKind, row: DuplicateItem) => void;
  /** Why the existing row could not be taken into use. */
  useError?: UseError | null;
}

/**
 * The rows a new or changed customer or site looks like (D148). A likely duplicate warns and can be saved
 * anyway; exactly the same name cannot. An archived customer is restored by an admin only.
 */
export function DuplicateNotice({
  problem,
  busy,
  onUse,
  onRestore,
  useError = null,
  onSaveAnyway,
}: DuplicateActions & { problem: DuplicateProblem; busy: boolean; onSaveAnyway: (accepted: string[]) => void }) {
  const { t } = useTranslation();
  const titleId = useId();
  const ref = useRef<HTMLElement>(null);
  const taken = problem.code === "name_taken";

  // The notice answers the user's save: it comes into view and is read out.
  useEffect(() => {
    ref.current?.focus();
  }, [problem]);

  return (
    <section ref={ref} className="duplicates" data-level={taken ? "error" : "warning"} role="alert" aria-labelledby={titleId} tabIndex={-1}>
      <h3 id={titleId}>{t(taken ? "customers.duplicates.nameTaken" : "customers.duplicates.possible")}</h3>
      <DuplicateRows kind="customers" rows={problem.customers} onUse={onUse} onRestore={onRestore} />
      <DuplicateRows kind="sites" rows={problem.sites} onUse={onUse} onRestore={onRestore} />
      <p>{t(taken ? "customers.duplicates.nameTakenHint" : "customers.duplicates.possibleHint")}</p>
      {useError && (
        <p className="register-error">
          {t(useError === "failed" ? "registers.errors.loadFailed" : "customers.duplicates.customerArchived")}
        </p>
      )}
      {!taken && (
        <button
          type="button"
          disabled={busy}
          onClick={() => {
            onSaveAnyway(shownIds(problem));
          }}
        >
          {t("customers.duplicates.saveAnyway")}
        </button>
      )}
    </section>
  );
}

function DuplicateRows({ kind, rows, onUse, onRestore }: DuplicateActions & { kind: PartyKind; rows: DuplicateItem[] }) {
  const { t } = useTranslation();
  const canRestore = useCanArchive(kind);
  if (rows.length === 0) return null;
  return (
    <>
      <h4>{t(`customers.duplicates.${kind}`)}</h4>
      <ul>
        {rows.map((row) => {
          const place = [row.street, [row.postal_code, row.city].filter(Boolean).join(" "), row.country]
            .filter(Boolean)
            .join(", ");
          return (
            <li key={row.id}>
              <div>
                <strong>{row.name}</strong>
                {row.archived && <span className="register-badge">{t("registers.archived")}</span>}
                <span className="duplicate-details">{[row.customer_name, place].filter(Boolean).join(" · ")}</span>
                {row.reasons.length > 0 && (
                  <span className="duplicate-details">
                    {row.reasons.map((reason) => t(`customers.duplicates.reasons.${reason}`)).join(", ")}
                  </span>
                )}
              </div>
              {!row.editable ? (
                <span className="duplicate-details">{t("customers.duplicates.otherPlace")}</span>
              ) : !row.archived ? (
                <button
                  type="button"
                  aria-label={t("customers.duplicates.useThisRow", { label: row.name })}
                  onClick={() => {
                    onUse(kind, row);
                  }}
                >
                  {t("customers.duplicates.useThis")}
                </button>
              ) : canRestore ? (
                <button
                  type="button"
                  aria-label={t("customers.duplicates.restoreRow", { label: row.name })}
                  onClick={() => {
                    onRestore(kind, row);
                  }}
                >
                  {t("customers.duplicates.restore")}
                </button>
              ) : (
                <span className="duplicate-details">{t("customers.duplicates.askAdmin")}</span>
              )}
            </li>
          );
        })}
      </ul>
    </>
  );
}

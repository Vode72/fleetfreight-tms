import { useEffect, useRef, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import type { ErrorKey, FieldErrors } from "../registers/editing";
import { EditPanel, FormFooter } from "../registers/EditPanel";
import { DuplicateNotice, type DuplicateActions } from "./DuplicateNotice";
import type { DuplicateProblem } from "./usePartyForm";

/** The side panel around the customer and the site form: loading, reading, errors and duplicates. */
export function PartyPanel({
  title,
  form,
  readOnly,
  notice,
  onClose,
  onUse,
  onRestore,
  useError,
  contacts,
  children,
}: DuplicateActions & {
  title: string;
  form: {
    ready: boolean;
    loadFailed: boolean;
    errors: FieldErrors;
    formError: ErrorKey | null;
    problem: DuplicateProblem | null;
    busy: boolean;
    submit: (accepted?: string[]) => Promise<void>;
  };
  /** The role reads the row but may not change it. */
  readOnly: boolean;
  notice?: string | null;
  onClose: () => void;
  /** The contact persons of a saved row: read by every role and saved apart from the form. */
  contacts?: ReactNode;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const ref = useRef<HTMLFormElement>(null);

  // The form is longer than the panel: a refused save shows its first field.
  useEffect(() => {
    if (Object.keys(form.errors).length > 0) ref.current?.querySelector<HTMLElement>("[aria-invalid=true], [data-invalid=true]")?.focus();
  }, [form.errors]);

  return (
    <EditPanel title={title} onClose={onClose}>
      {form.loadFailed ? (
        <p role="alert" className="register-error edit-body">
          {t("registers.errors.loadFailed")}
        </p>
      ) : !form.ready ? (
        <p role="status" className="muted edit-body">
          {t("registers.loading")}
        </p>
      ) : (
        <form
          ref={ref}
          className="edit-form"
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            if (!readOnly) void form.submit();
          }}
        >
          <div className="edit-body">
            {notice && <p className="muted">{notice}</p>}
            <fieldset className="party-fields" disabled={readOnly}>
              {children}
            </fieldset>
            {form.problem && (
              <DuplicateNotice
                problem={form.problem}
                busy={form.busy}
                onUse={onUse}
                onRestore={onRestore}
                useError={useError}
                onSaveAnyway={(accepted) => void form.submit(accepted)}
              />
            )}
            {contacts}
          </div>
          {!readOnly && <FormFooter error={form.formError} busy={form.busy} onCancel={onClose} />}
        </form>
      )}
    </EditPanel>
  );
}

/** The short form of the order's side panel shows the rest of the fields on request (D149). */
export function ShowAllButton({ onClick }: { onClick: () => void }) {
  const { t } = useTranslation();
  return (
    <button type="button" className="party-show-all" onClick={onClick}>
      {t("customers.form.showAll")}
    </button>
  );
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="edit-section">
      <legend>{title}</legend>
      <div className="edit-grid">{children}</div>
    </fieldset>
  );
}

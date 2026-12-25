import { useCallback } from "react";
import { useTranslation } from "react-i18next";

import { useLoad } from "../orders/useLoad";
import { EditPanel } from "../registers/EditPanel";
import { ContactForm } from "./ContactForm";
import { readContacts, type ContactItem } from "./contacts";
import "./contacts.css";

/** Uusi yhteyshenkilö for the order's orderer (D149, D150): the role orders is suggested. */
export function NewContactPanel({
  customerId,
  name,
  onSaved,
  onClose,
}: {
  customerId: string;
  name: string;
  onSaved: (row: ContactItem) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const subject = { customer_id: customerId };
  const loader = useCallback((signal: AbortSignal) => readContacts({ customer_id: customerId }, false, signal), [customerId]);
  const { state, retry } = useLoad(customerId, loader);

  if (state.status === "ok")
    return (
      <ContactForm
        subject={subject}
        list={state.data}
        contact={null}
        initialName={name}
        initialRole="orders"
        onSaved={onSaved}
        onClose={onClose}
      />
    );
  return (
    <EditPanel title={t("contacts.add")} onClose={onClose}>
      <div className="edit-body">
        {state.status === "loading" ? (
          <p role="status" className="muted">
            {t("registers.loading")}
          </p>
        ) : (
          <p role="alert" className="register-error">
            {t("registers.errors.loadFailed")}{" "}
            <button type="button" onClick={retry}>
              {t("registers.retry")}
            </button>
          </p>
        )}
      </div>
    </EditPanel>
  );
}

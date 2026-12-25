import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import { ArchiveDialog } from "../registers/ArchiveDialog";
import { saveFailure, type ErrorKey } from "../registers/editing";
import { CheckField, EditPanel } from "../registers/EditPanel";
import { ContactForm } from "./ContactForm";
import { languageName, missingDetails, readContacts, type ContactItem, type ContactList, type ContactSubject } from "./contacts";
import "./contacts.css";

type Open = { kind: "form"; contact: ContactItem | null } | { kind: "archive"; contact: ContactItem };

/**
 * Yhteyshenkilöt (D123, D150) of a customer, a carrier or a place. Each change is saved at once,
 * apart from the form the section stands in; its own panels are drawn over that form.
 */
export function ContactsSection({ subject }: { subject: ContactSubject }) {
  const { t, i18n } = useTranslation();
  const titleId = useId();
  const sectionRef = useRef<HTMLElement>(null);
  const [includeArchived, setIncludeArchived] = useState(false);
  // The old rows stay on the screen while they are read again.
  const [list, setList] = useState<ContactList | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [open, setOpen] = useState<Open | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ErrorKey | null>(null);
  const subjectKey = JSON.stringify(subject);

  useEffect(() => {
    const controller = new AbortController();
    readContacts(JSON.parse(subjectKey) as ContactSubject, includeArchived, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        setLoadFailed(data === null);
        if (!data) return;
        setList(data);
      })
      .catch(() => {
        if (!controller.signal.aborted) setLoadFailed(true);
      });
    return () => {
      controller.abort();
    };
  }, [subjectKey, includeArchived, refreshKey]);

  // After a change the button that was pressed may be gone with its row: the focus stays here.
  const changed = refreshKey > 0;
  useEffect(() => {
    if (changed && document.activeElement === document.body) sectionRef.current?.focus();
  }, [changed, list]);

  const refresh = () => {
    setOpen(null);
    setError(null);
    setRefreshKey((n) => n + 1);
  };
  const close = () => {
    setOpen(null);
  };

  const choosePrimary = async (contact: ContactItem) => {
    setBusy(true);
    setError(null);
    try {
      const result = await api.PATCH("/contacts/{contact_id}", {
        params: { path: { contact_id: contact.id } },
        body: { is_primary: true },
      });
      if (result.data) refresh();
      else {
        setError(saveFailure(result.response.status, result.error).message);
        // Someone else may have changed the row meanwhile.
        setRefreshKey((n) => n + 1);
      }
    } catch {
      setError("registers.errors.saveFailed");
    }
    setBusy(false);
  };

  return (
    <section
      ref={sectionRef}
      className="contacts"
      aria-labelledby={titleId}
      tabIndex={-1}
      onKeyDown={(event) => {
        // Enter on the check box would save the form the section stands in.
        const target = event.target as HTMLElement;
        if (event.key === "Enter" && target.tagName === "INPUT" && sectionRef.current?.contains(target)) event.preventDefault();
      }}
    >
      <h3 id={titleId}>{t("contacts.title")}</h3>
      {loadFailed && (
        <p role="alert" className="register-error">
          {t("contacts.loadFailed")}{" "}
          <button
            type="button"
            onClick={() => {
              setRefreshKey((n) => n + 1);
            }}
          >
            {t("registers.retry")}
          </button>
        </p>
      )}
      {!list && !loadFailed && (
        <p role="status" className="muted">
          {t("registers.loading")}
        </p>
      )}
      {list && (
        <>
          {list.items.length === 0 ? (
            <p className="muted">{t("contacts.empty")}</p>
          ) : (
            <ul className="contact-list">
              {list.items.map((contact) => (
                <li key={contact.id} data-archived={contact.archived_at ? "" : undefined}>
                  <p>
                    <strong>{contact.name}</strong>
                    {contact.title && `, ${contact.title}`}
                  </p>
                  <p className="contact-marks">
                    <span>{t(`contacts.role.${contact.role}`)}</span>
                    {contact.is_primary && <span className="register-badge">{t("contacts.primary")}</span>}
                    {contact.archived_at && <span className="register-badge">{t("registers.archived")}</span>}
                  </p>
                  <ContactDetails contact={contact} language={i18n.language} />
                  {list.can_edit && (
                    <div className="register-row-actions">
                      {!contact.archived_at && (
                        <button
                          type="button"
                          aria-label={t("registers.form.editRow", { label: contact.name })}
                          onClick={() => {
                            setOpen({ kind: "form", contact });
                          }}
                        >
                          {t("registers.form.edit")}
                        </button>
                      )}
                      {!contact.archived_at && !contact.is_primary && (
                        <button
                          type="button"
                          disabled={busy}
                          aria-label={t("contacts.makePrimaryRow", { label: contact.name })}
                          onClick={() => void choosePrimary(contact)}
                        >
                          {t("contacts.makePrimary")}
                        </button>
                      )}
                      <button
                        type="button"
                        aria-label={t(contact.archived_at ? "registers.archive.restoreRow" : "registers.archive.archiveRow", {
                          label: contact.name,
                        })}
                        onClick={() => {
                          setOpen({ kind: "archive", contact });
                        }}
                      >
                        {t(contact.archived_at ? "registers.archive.restore" : "registers.archive.archive")}
                      </button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
          {error && (
            <p role="alert" className="register-error">
              {t(error)}
            </p>
          )}
          {list.can_edit && <p className="edit-hint contact-note">{t("contacts.savedAtOnce")}</p>}
          <div className="contact-tools">
            {list.can_edit && (
              <button
                type="button"
                onClick={() => {
                  setOpen({ kind: "form", contact: null });
                }}
              >
                {t("contacts.add")}
              </button>
            )}
            <CheckField label={t("registers.includeArchived")} checked={includeArchived} onChange={setIncludeArchived} />
          </div>
        </>
      )}
      {open &&
        list &&
        createPortal(
          open.kind === "form" ? (
            <ContactForm subject={subject} list={list} contact={open.contact} onSaved={refresh} onClose={close} />
          ) : (
            <ArchiveDialog
              target={{
                kind: "contacts",
                id: open.contact.id,
                label: open.contact.name,
                archived: Boolean(open.contact.archived_at),
              }}
              onDone={refresh}
              onClose={close}
            />
          ),
          document.body,
        )}
    </section>
  );
}

/** Phone, email and language; what the role may not see is said, and so is what is missing. */
function ContactDetails({ contact, language }: { contact: ContactItem; language: string }) {
  const { t } = useTranslation();
  const missing = missingDetails(contact).filter((field) => contact.contact_details_visible || field === "language");
  return (
    <div className="contact-details">
      {!contact.contact_details_visible && (
        <span className="muted">
          {t("contacts.detailsLabel")}: {t("contacts.hidden")}
        </span>
      )}
      {contact.phone && <a href={`tel:${contact.phone.replace(/[ -]/g, "")}`}>{contact.phone}</a>}
      {contact.email && <a href={`mailto:${contact.email}`}>{contact.email}</a>}
      {contact.language && (
        <span>
          {t("contacts.fields.language")}: {languageName(contact.language, language)}
        </span>
      )}
      {missing.length > 0 && !contact.archived_at && (
        <span className="register-warning">
          {t("contacts.missingRow", { fields: missing.map((field) => t(`contacts.missing.${field}`)).join(", ") })}
        </span>
      )}
    </div>
  );
}

/** The contacts alone in a side panel: a carrier, or a terminal the role may not edit. */
export function ContactsPanel({ name, subject, onClose }: { name: string; subject: ContactSubject; onClose: () => void }) {
  return (
    <EditPanel title={name} onClose={onClose}>
      <div className="edit-body">
        <ContactsSection subject={subject} />
      </div>
    </EditPanel>
  );
}

import { useEffect, useRef, useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import { changedFields, orNull } from "../customers/usePartyForm";
import { saveFailure, type ErrorKey, type FieldErrors } from "../registers/editing";
import { CheckField, EditPanel, FormFooter, SelectField, TextField } from "../registers/EditPanel";
import { CONTACT_ROLES, languageName, missingDetails, type ContactItem, type ContactList, type ContactSubject } from "./contacts";

interface Values {
  name: string;
  title: string;
  role: components["schemas"]["ContactRole"] | "";
  phone: string;
  email: string;
  language: string;
}

function toBody(values: Values, isPrimary: boolean) {
  return {
    name: values.name,
    title: orNull(values.title),
    // An empty role is left out: the server answers that it is missing.
    role: (values.role || undefined) as ContactItem["role"],
    phone: orNull(values.phone),
    email: orNull(values.email),
    language: orNull(values.language),
    is_primary: isPrimary,
  };
}

/**
 * Add (`contact` null) or edit a contact person (D150). The rules are the backend's. The first
 * contact of a role is offered as its primary one, and a missing phone, email or language is told
 * but does not stop the save.
 */
export function ContactForm({
  subject,
  list,
  contact,
  initialName = "",
  initialRole = "",
  onSaved,
  onClose,
}: {
  subject: ContactSubject;
  list: ContactList;
  contact: ContactItem | null;
  initialName?: string;
  initialRole?: Values["role"];
  onSaved: (row: ContactItem) => void;
  onClose: () => void;
}) {
  const { t, i18n } = useTranslation();
  const [values, setValues] = useState<Values>(
    contact
      ? fromItem(contact)
      : { name: initialName, title: "", role: initialRole, phone: "", email: "", language: list.suggested_language ?? "" },
  );
  const [primaryByHand, setPrimaryByHand] = useState<boolean | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<ErrorKey | null>(null);
  const [busy, setBusy] = useState(false);
  const ref = useRef<HTMLFormElement>(null);

  useEffect(() => {
    if (Object.keys(errors).length > 0) ref.current?.querySelector<HTMLElement>("[aria-invalid=true]")?.focus();
  }, [errors]);

  const others = list.items.filter((c) => c.role === values.role && c.id !== contact?.id && !c.archived_at);
  // In a new role the contact is suggested as primary only when it is the first one there.
  const sameRole = contact !== null && contact.role === values.role;
  const isPrimary = primaryByHand ?? (sameRole ? contact.is_primary : values.role !== "" && others.length === 0);
  const leavesRole = contact?.is_primary && !sameRole ? contact.role : null;
  const replaced = isPrimary ? others.find((c) => c.is_primary) : undefined;
  const missing = missingDetails({
    phone: orNull(values.phone),
    email: orNull(values.email),
    language: orNull(values.language),
  });
  const languages = [...new Set([...list.languages, ...(values.language ? [values.language] : [])])]
    .map((code) => ({ value: code, label: languageName(code, i18n.language) }))
    .sort((a, b) => a.label.localeCompare(b.label, i18n.language));

  const text = (field: "name" | "title" | "phone" | "email", maxLength: number, extra: { required?: boolean; hint?: string } = {}) => (
    <TextField
      label={t(`contacts.fields.${field}`)}
      value={values[field]}
      error={errors[field]}
      maxLength={maxLength}
      onChange={(value) => {
        setValues((old) => ({ ...old, [field]: value }));
      }}
      {...extra}
    />
  );

  const submit = async (event: SubmitEvent) => {
    event.preventDefault();
    // The panel is drawn over another form: its own save must not follow.
    event.stopPropagation();
    setBusy(true);
    setErrors({});
    setFormError(null);
    try {
      const body = toBody(values, isPrimary);
      const result = contact
        ? await api.PATCH("/contacts/{contact_id}", {
            params: { path: { contact_id: contact.id } },
            body: changedFields(body, toBody(fromItem(contact), contact.is_primary)),
          })
        : await api.POST("/contacts", { body: { ...subject, ...body } });
      if (result.data) {
        onSaved(result.data);
        return;
      }
      const failure = saveFailure(result.response.status, result.error);
      setErrors(failure.fields);
      setFormError(Object.keys(failure.fields).length > 0 ? "registers.errors.checkFields" : failure.message);
    } catch {
      setFormError("registers.errors.saveFailed");
    }
    setBusy(false);
  };

  return (
    <EditPanel title={t(contact ? "contacts.edit" : "contacts.add")} onClose={onClose}>
      <form ref={ref} className="edit-form" noValidate onSubmit={(event) => void submit(event)}>
        <div className="edit-body">
          <div className="edit-grid">
            {text("name", 200, { required: true, hint: t("contacts.nameHint") })}
            {text("title", 100)}
            <SelectField
              label={t("contacts.fields.role")}
              required
              value={values.role}
              error={errors.role}
              options={CONTACT_ROLES.map((role) => ({ value: role, label: t(`contacts.role.${role}`) }))}
              emptyLabel={t("registers.form.choose")}
              onChange={(value) => {
                setValues((old) => ({ ...old, role: CONTACT_ROLES.find((role) => role === value) ?? "" }));
              }}
            />
            <SelectField
              label={t("contacts.fields.language")}
              hint={t("contacts.languageHint")}
              value={values.language}
              error={errors.language}
              options={languages}
              emptyLabel={t("registers.form.unknown")}
              onChange={(language) => {
                setValues((old) => ({ ...old, language }));
              }}
            />
            {text("phone", 30, { hint: t("contacts.phoneHint") })}
            {text("email", 254)}
            <div className="edit-wide">
              <CheckField label={t("contacts.primaryChoice")} checked={isPrimary} onChange={setPrimaryByHand} />
              {replaced && <p className="edit-hint contact-note">{t("contacts.replaces", { name: replaced.name })}</p>}
              {leavesRole && (
                <p className="edit-hint contact-note">{t("contacts.leavesRole", { role: t(`contacts.role.${leavesRole}`) })}</p>
              )}
            </div>
            {missing.length > 0 && (
              <p className="edit-hint contact-note edit-wide">
                {t("contacts.missingForm", { fields: missing.map((field) => t(`contacts.missing.${field}`)).join(", ") })}
              </p>
            )}
          </div>
        </div>
        <FormFooter error={formError} busy={busy} onCancel={onClose} />
      </form>
    </EditPanel>
  );
}

function fromItem(contact: ContactItem): Values {
  return {
    name: contact.name,
    title: contact.title ?? "",
    role: contact.role,
    phone: contact.phone ?? "",
    email: contact.email ?? "",
    language: contact.language ?? "",
  };
}

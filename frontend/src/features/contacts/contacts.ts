import { api } from "../../api/client";
import type { components } from "../../api/schema";

export type ContactItem = components["schemas"]["ContactItem"];
export type ContactList = components["schemas"]["ContactList"];
export type ContactRole = components["schemas"]["ContactRole"];

/** Whose contacts: exactly one of a customer, a carrier or a place (D123). */
export type ContactSubject = { customer_id: string } | { carrier_id: string } | { location_id: string };

export const CONTACT_ROLES: readonly ContactRole[] = ["orders", "invoicing", "operations", "site", "customs", "other"];

/** The subject's contacts, or null when the subject is gone. */
export async function readContacts(
  subject: ContactSubject,
  includeArchived: boolean,
  signal: AbortSignal,
): Promise<ContactList | null> {
  const { data, response } = await api.GET("/contacts", {
    params: { query: { ...subject, include_archived: includeArchived } },
    signal,
  });
  if (data) return data;
  if (response.status === 404) return null;
  throw new Error("contacts failed");
}

/** "Finnish" for "fi" in the language of the UI. */
export function languageName(code: string, uiLanguage: string): string {
  const name = new Intl.DisplayNames([uiLanguage], { type: "language" }).of(code) ?? code;
  return name.charAt(0).toLocaleUpperCase(uiLanguage) + name.slice(1);
}

/** The details a message or a call to the person needs and the row does not have. */
export function missingDetails(row: { phone: string | null; email: string | null; language: string | null }) {
  return (["phone", "email", "language"] as const).filter((field) => !row[field]);
}

import { useState } from "react";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import { CustomerForm } from "../customers/CustomerForm";
import type { DuplicateActions, PartyKind, UseError } from "../customers/DuplicateNotice";
import { SiteForm } from "../customers/SiteForm";
import { NewContactPanel } from "../contacts/NewContactPanel";
import { ArchiveDialog, type ArchiveTarget } from "../registers/ArchiveDialog";
import { customerOption, ordersContact, placeOption, type CustomerOption } from "./choices";
import { contactName, type ContactChoice, type NamedChoice, type PlaceChoice } from "./orderForm";

/** What a lookup of the order form asks for: a new row, and what to do with the saved one. */
export type NewParty =
  | {
      kind: "customers";
      name: string;
      onChosen: (customer: CustomerOption) => void;
      /** The customer's own site came with it: made in the same save, or found as a duplicate. */
      onSite?: (place: PlaceChoice) => void;
    }
  | { kind: "sites"; name: string; customer: NamedChoice | null; onChosen: (place: PlaceChoice) => void }
  | { kind: "contacts"; name: string; customerId: string; onChosen: (contact: ContactChoice) => void };

async function readCustomer(id: string) {
  const { data } = await api.GET("/customers/{customer_id}", { params: { path: { customer_id: id } } });
  if (!data) throw new Error("customer failed");
  return data;
}

/** An existing customer as a choice; without its contact when that cannot be read. */
async function existingCustomer(row: components["schemas"]["CustomerDetail"]): Promise<CustomerOption> {
  const { data } = await api
    .GET("/lookups/contacts", { params: { query: { customer_id: row.id, role: "orders", limit: 1 } } })
    .catch(() => ({ data: undefined }));
  const first = data?.items[0]; // the primary one comes first
  return { ...customerOption(row), orders_contact: first?.is_primary ? ordersContact(first) : null };
}

async function readSite(id: string) {
  const { data } = await api.GET("/customer-sites/{site_id}", { params: { path: { site_id: id } } });
  if (!data) throw new Error("site failed");
  return data;
}

/**
 * Uusi asiakas, paikka tai yhteyshenkilö (D149, D150): the register's own form in a side panel over the order form,
 * which stays as it is underneath. The saved row, or an existing one the duplicate warning found,
 * is chosen on the order.
 */
export function NewPartyPanel({ request, onClose }: { request: NewParty; onClose: () => void }) {
  const [archiving, setArchiving] = useState<ArchiveTarget | null>(null);
  const [useError, setUseError] = useState<UseError | null>(null);

  const chooseSite = (site: components["schemas"]["SiteDetail"]) => {
    if (request.kind === "sites") request.onChosen(placeOption(site));
    else if (request.kind === "customers") request.onSite?.(placeOption(site));
  };

  const takeExisting = async (kind: PartyKind, id: string) => {
    setUseError(null);
    try {
      if (kind === "customers") {
        // Only a customer's own form finds customers.
        if (request.kind === "customers") request.onChosen(await existingCustomer(await readCustomer(id)));
      } else {
        const site = await readSite(id);
        // The site of an existing customer: the customer is that one.
        if (request.kind === "customers") {
          const customer = await readCustomer(site.customer_id);
          // Archiving a customer leaves its sites in use (D148), but an order cannot take it.
          if (customer.archived_at !== null) {
            setArchiving(null);
            setUseError("customerArchived");
            return;
          }
          request.onChosen(await existingCustomer(customer));
        }
        chooseSite(site);
      }
      onClose();
    } catch {
      setArchiving(null);
      setUseError("failed");
    }
  };

  const duplicates: DuplicateActions = {
    useError,
    onUse: (kind, row) => void takeExisting(kind, row.id),
    onRestore: (kind, row) => {
      setArchiving({ kind, id: row.id, label: row.name, archived: true });
    },
  };

  if (request.kind === "contacts")
    return (
      <NewContactPanel
        customerId={request.customerId}
        name={request.name}
        onSaved={(row) => {
          request.onChosen({ id: row.id, name: contactName(row), archived: false, role: row.role });
          onClose();
        }}
        onClose={onClose}
      />
    );
  return (
    <>
      {request.kind === "customers" ? (
        <CustomerForm
          customerId={null}
          initialName={request.name}
          short
          onSaved={(row) => {
            request.onChosen(customerOption(row));
            if (row.site) chooseSite(row.site);
            onClose();
          }}
          onClose={onClose}
          {...duplicates}
        />
      ) : (
        <SiteForm
          siteId={null}
          initialName={request.name}
          initialCustomer={request.customer}
          short
          onSaved={(row) => {
            chooseSite(row);
            onClose();
          }}
          onClose={onClose}
          {...duplicates}
        />
      )}
      {archiving && (
        <ArchiveDialog
          target={archiving}
          onDone={() => void takeExisting(archiving.kind as PartyKind, archiving.id)}
          onClose={() => {
            setArchiving(null);
          }}
        />
      )}
    </>
  );
}

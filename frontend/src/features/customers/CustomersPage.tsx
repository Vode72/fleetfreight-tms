import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import { Tabs } from "../../layout/Tabs";
import { ArchiveDialog, useCanArchive, useCanEditRegisters, type ArchiveTarget } from "../registers/ArchiveDialog";
import { RegisterList, type Column } from "../registers/RegisterList";
import { AddButton } from "../registers/RegisterLists";
import type { FetchPage } from "../registers/useRegisterList";
import { CustomerForm } from "./CustomerForm";
import type { DuplicateActions, PartyKind } from "./DuplicateNotice";
import { SiteForm } from "./SiteForm";
import "../registers/registers.css";
import "./customers.css";

type CustomerItem = components["schemas"]["CustomerItem"];
type SiteItem = components["schemas"]["SiteItem"];

const fetchCustomers: FetchPage<CustomerItem> = async (query, signal) =>
  (await api.GET("/customers", { params: { query }, signal })).data;
const fetchSites: FetchPage<SiteItem> = async (query, signal) =>
  (await api.GET("/customer-sites", { params: { query }, signal })).data;

/**
 * Asiakkaat (D122, D148): customers and their own places. Admins and planners add and edit; only
 * admins archive a customer. The open form belongs to the page, because a likely duplicate found
 * in one form may be opened in the other.
 */
export function CustomersPage() {
  const { t } = useTranslation();
  const [open, setOpen] = useState<{ kind: PartyKind; id: string | null } | null>(null);
  const [archiving, setArchiving] = useState<ArchiveTarget | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  const saved = () => {
    setOpen(null);
    setArchiving(null);
    setRefreshKey((n) => n + 1);
  };
  const close = () => {
    setOpen(null);
  };
  const duplicates: DuplicateActions = {
    onUse: (kind, row) => {
      setOpen({ kind, id: row.id });
    },
    onRestore: (kind, row) => {
      setOpen(null);
      setArchiving({ kind, id: row.id, label: row.name, archived: true });
    },
  };
  const list = {
    refreshKey,
    onOpen: (kind: PartyKind, id: string | null) => {
      setOpen({ kind, id });
    },
    onArchive: setArchiving,
  };

  return (
    <>
      <h1 className="page-title">{t("customers.title")}</h1>
      <Tabs
        label={t("customers.tabsLabel")}
        tabs={[
          { id: "customers", label: t("customers.tabs.customers"), panel: <CustomersList {...list} /> },
          { id: "sites", label: t("customers.tabs.sites"), panel: <SitesList {...list} /> },
        ]}
      />
      {open?.kind === "customers" && (
        <CustomerForm key={open.id} customerId={open.id} onSaved={saved} onClose={close} {...duplicates} />
      )}
      {open?.kind === "sites" && (
        <SiteForm key={open.id} siteId={open.id} onSaved={saved} onClose={close} {...duplicates} />
      )}
      {archiving && (
        <ArchiveDialog
          target={archiving}
          onDone={saved}
          onClose={() => {
            setArchiving(null);
          }}
        />
      )}
    </>
  );
}

interface ListProps {
  refreshKey: number;
  onOpen: (kind: PartyKind, id: string | null) => void;
  onArchive: (target: ArchiveTarget) => void;
}

function RowActions({
  kind,
  row,
  archivable,
  onOpen,
  onArchive,
}: Omit<ListProps, "refreshKey"> & {
  kind: PartyKind;
  row: { id: string; name: string; archived_at: string | null };
  archivable: boolean;
}) {
  const { t } = useTranslation();
  // An archived row is opened for reading: old orders still refer to it (D72).
  const canEdit = useCanEditRegisters() && !row.archived_at;
  const canArchive = useCanArchive(kind) && archivable;
  return (
    <>
      <button
        type="button"
        aria-label={t(canEdit ? "registers.form.editRow" : "customers.openRow", { label: row.name })}
        onClick={() => {
          onOpen(kind, row.id);
        }}
      >
        {t(canEdit ? "registers.form.edit" : "customers.open")}
      </button>
      {canArchive && (
        <button
          type="button"
          aria-label={t(row.archived_at ? "registers.archive.restoreRow" : "registers.archive.archiveRow", { label: row.name })}
          onClick={() => {
            onArchive({ kind, id: row.id, label: row.name, archived: Boolean(row.archived_at) });
          }}
        >
          {t(row.archived_at ? "registers.archive.restore" : "registers.archive.archive")}
        </button>
      )}
    </>
  );
}

function CustomersList({ refreshKey, onOpen, onArchive }: ListProps) {
  const { t } = useTranslation();
  const canEdit = useCanEditRegisters();
  const columns = useMemo<Column<CustomerItem>[]>(() => {
    const none = t("registers.none");
    return [
      {
        id: "name",
        header: t("registers.columns.name"),
        cell: (r) => (
          <>
            {r.name}
            {r.type === "own_company" && <span className="register-badge">{t("customers.ownCompany")}</span>}
            {r.is_occasional && <span className="register-badge">{t("customers.occasional")}</span>}
          </>
        ),
      },
      { id: "city", header: t("registers.columns.city"), cell: (r) => r.city ?? none },
      { id: "country", header: t("registers.columns.country"), cell: (r) => r.country },
      { id: "businessId", header: t("customers.columns.businessId"), cell: (r) => r.business_id ?? none },
      { id: "department", header: t("customers.columns.department"), cell: (r) => r.department_name ?? none },
      { id: "invoice", header: t("customers.columns.invoiceCustomer"), cell: (r) => r.invoice_customer_name ?? none },
    ];
  }, [t]);

  return (
    <RegisterList
      label={t("customers.tabs.customers")}
      searchHint={t("customers.searchHint.customers")}
      columns={columns}
      fetchPage={fetchCustomers}
      filterKey=""
      refreshKey={refreshKey}
      toolbarActions={
        canEdit && (
          <AddButton
            label={t("customers.form.addCustomer")}
            onClick={() => {
              onOpen("customers", null);
            }}
          />
        )
      }
      rowActions={(row) => (
        <RowActions kind="customers" row={row} archivable={row.type !== "own_company"} onOpen={onOpen} onArchive={onArchive} />
      )}
    />
  );
}

function SitesList({ refreshKey, onOpen, onArchive }: ListProps) {
  const { t } = useTranslation();
  const canEdit = useCanEditRegisters();
  const columns = useMemo<Column<SiteItem>[]>(() => {
    const none = t("registers.none");
    return [
      { id: "name", header: t("registers.columns.name"), cell: (r) => r.name },
      { id: "customer", header: t("customers.columns.customer"), cell: (r) => r.customer_name },
      { id: "address", header: t("customers.columns.address"), cell: (r) => r.address ?? none },
      {
        id: "city",
        header: t("registers.columns.city"),
        cell: (r) => [r.postal_code, r.city].filter(Boolean).join(" ") || none,
      },
      { id: "country", header: t("registers.columns.country"), cell: (r) => r.country },
      { id: "booking", header: t("customers.columns.booking"), cell: (r) => t(r.booking_required ? "registers.yes" : "registers.no") },
      {
        id: "location",
        header: t("registers.columns.location"),
        // D101: missing coordinates are shown, never guessed.
        cell: (r) =>
          r.has_coordinates ? t("registers.yes") : <span className="register-warning">{t("registers.locationMissing")}</span>,
      },
    ];
  }, [t]);

  return (
    <RegisterList
      label={t("customers.tabs.sites")}
      searchHint={t("customers.searchHint.sites")}
      columns={columns}
      fetchPage={fetchSites}
      filterKey=""
      refreshKey={refreshKey}
      toolbarActions={
        canEdit && (
          <AddButton
            label={t("customers.form.addSite")}
            onClick={() => {
              onOpen("sites", null);
            }}
          />
        )
      }
      rowActions={(row) => <RowActions kind="sites" row={row} archivable onOpen={onOpen} onArchive={onArchive} />}
    />
  );
}

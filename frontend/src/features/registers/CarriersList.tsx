import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import { ContactsPanel } from "../contacts/ContactsSection";
import { RegisterList, type Column } from "./RegisterList";
import type { FetchPage } from "./useRegisterList";

type CarrierItem = components["schemas"]["CarrierItem"];

const fetchCarriers: FetchPage<CarrierItem> = async (query, signal) =>
  (await api.GET("/carriers", { params: { query }, signal })).data;

/** Kuljetusliikkeet (D150): the list and the carriers' contacts; the rest is not edited here yet. */
export function CarriersList() {
  const { t } = useTranslation();
  const [open, setOpen] = useState<CarrierItem | null>(null);
  const columns = useMemo<Column<CarrierItem>[]>(
    () => [
      { id: "name", header: t("registers.columns.name"), cell: (r) => r.name },
      { id: "country", header: t("registers.columns.country"), cell: (r) => r.country },
      {
        id: "agreement",
        header: t("registers.columns.agreement"),
        cell: (r) => t(r.agreement ? `registers.agreement.${r.agreement}` : "registers.agreement.own"),
      },
    ],
    [t],
  );

  return (
    <>
      <RegisterList
        label={t("registers.tabs.carriers")}
        searchHint={t("registers.searchHint.carriers")}
        columns={columns}
        fetchPage={fetchCarriers}
        filterKey=""
        rowActions={(row) => (
          <ContactsButton
            label={row.name}
            onClick={() => {
              setOpen(row);
            }}
          />
        )}
      />
      {open && (
        <ContactsPanel
          name={open.name}
          subject={{ carrier_id: open.id }}
          onClose={() => {
            setOpen(null);
          }}
        />
      )}
    </>
  );
}

export function ContactsButton({ label, onClick }: { label: string; onClick: () => void }) {
  const { t } = useTranslation();
  return (
    <button type="button" aria-label={t("contacts.openRow", { label })} onClick={onClick}>
      {t("contacts.title")}
    </button>
  );
}

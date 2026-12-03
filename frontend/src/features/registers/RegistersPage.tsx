import { useTranslation } from "react-i18next";

import { Tabs } from "../../layout/Tabs";
import { LoadUnitsList, TerminalsList, TrucksList } from "./RegisterLists";
import "./registers.css";

/**
 * Rekisterinäkymät: lists of trucks, load units and terminals. Admins and planners add and edit
 * trucks and terminals and archive or restore rows of all three (D72); the load unit form comes later.
 */
export function RegistersPage() {
  const { t } = useTranslation();

  return (
    <>
      <h1 className="page-title">{t("registers.title")}</h1>
      <Tabs
        label={t("registers.tabsLabel")}
        tabs={[
          { id: "trucks", label: t("registers.tabs.trucks"), panel: <TrucksList /> },
          { id: "load-units", label: t("registers.tabs.loadUnits"), panel: <LoadUnitsList /> },
          { id: "terminals", label: t("registers.tabs.terminals"), panel: <TerminalsList /> },
        ]}
      />
    </>
  );
}

import { useTranslation } from "react-i18next";

import { Tabs } from "../../layout/Tabs";
import { LoadUnitsList, TerminalsList, TrucksList } from "./RegisterLists";
import "./registers.css";

/** Rekisterinäkymät: read-only lists of trucks, load units and terminals. Editing comes later. */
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

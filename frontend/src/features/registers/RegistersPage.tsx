import { useTranslation } from "react-i18next";

import { Tabs } from "../../layout/Tabs";
import { CarriersList } from "./CarriersList";
import { DepartmentsList } from "./DepartmentsList";
import { LoadUnitsList, TerminalsList, TrucksList } from "./RegisterLists";
import "./registers.css";

/**
 * Rekisterinäkymät: lists of trucks, load units, terminals, carriers and departments. Admins and planners
 * add and edit equipment and terminals; departments are maintained by admins (D148). Rows are
 * archived and restored, not deleted (D72). Of a carrier only its contacts are edited (D150).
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
          { id: "carriers", label: t("registers.tabs.carriers"), panel: <CarriersList /> },
          { id: "departments", label: t("registers.tabs.departments"), panel: <DepartmentsList /> },
        ]}
      />
    </>
  );
}

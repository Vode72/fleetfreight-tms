import { useTranslation } from "react-i18next";

import { DepartmentsNotice } from "../../departments/DepartmentsNotice";
import { useDepartments } from "../../departments/useDepartments";
import { SelectInput } from "./FormFields";
import { fieldLabel } from "./labels";
import type { NamedChoice, OrderForm } from "./orderForm";

/**
 * Osasto (D141): chosen by hand, or left to the server, which suggests the orderer's default or
 * the user's own when the order is saved. On a confirmed order it is only shown: it changes with
 * Siirrä osastolle.
 */
export function DepartmentField({ form, set, locked }: { form: OrderForm; set: (patch: Partial<OrderForm>) => void; locked: boolean }) {
  const { t } = useTranslation();
  const { state, retry } = useDepartments();
  const label = fieldLabel(t, "department_id");
  const { department } = form;

  if (locked)
    return (
      <div className="edit-field">
        <span className="order-filter-label">{label}</span>
        <span>{department?.name ?? t("orders.none")}</span>
        <span className="edit-hint">{t("orders.form.departmentLocked")}</span>
      </div>
    );

  const offered = state.status === "ok" ? state.data : [];
  // The order's own department stays in the list when it is archived or the list is not here (D72).
  const options: NamedChoice[] = [
    ...(department && !offered.some((d) => d.id === department.id) ? [department] : []),
    ...offered.map((d) => ({ ...d, archived: false })),
  ];
  const manual = form.department_source === "manual";
  return (
    <SelectInput
      path="department_id"
      label={label}
      value={department?.id ?? ""}
      emptyLabel={t("orders.form.departmentSuggest")}
      options={options.map((d) => ({ value: d.id, label: d.archived ? `${d.name} (${t("orders.archived")})` : d.name }))}
      hint={
        <>
          <DepartmentsNotice state={state} retry={retry} />
          <span>{t(manual ? "orders.form.departmentManual" : "orders.form.departmentDerived")}</span>
        </>
      }
      onChange={(id) => {
        const chosen = options.find((d) => d.id === id);
        set(
          chosen
            ? { department: chosen, department_source: "manual" }
            : { department: null, department_source: null },
        );
      }}
    />
  );
}

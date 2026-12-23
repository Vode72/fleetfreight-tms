import { useTranslation } from "react-i18next";

import type { LoadState } from "../features/orders/useLoad";
import type { Department } from "./useDepartments";

/**
 * Why there is no department to choose (D141): the list is loading, could not be loaded, or is
 * empty. Nothing when there are departments.
 */
export function DepartmentsNotice({ state, retry }: { state: LoadState<Department[]>; retry: () => void }) {
  const { t } = useTranslation();
  if (state.status === "loading") return <span role="status">{t("departments.loading")}</span>;
  if (state.status === "error")
    return (
      <span role="alert">
        {t("departments.error")}{" "}
        <button type="button" onClick={retry}>
          {t("orders.retry")}
        </button>
      </span>
    );
  return state.data.length === 0 ? <strong className="departments-none">{t("departments.none")}</strong> : null;
}

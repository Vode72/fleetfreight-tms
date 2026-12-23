import { api } from "../api/client";
import type { components } from "../api/schema";
import { useLoad, type LoadState } from "../features/orders/useLoad";

export type Department = components["schemas"]["DepartmentLookup"];

async function loadDepartments(signal: AbortSignal): Promise<Department[]> {
  const { data } = await api.GET("/lookups/departments", { signal });
  if (!data) throw new Error("departments failed");
  return data.items;
}

/** The active departments in the list's own order (D141). An empty list is an answer, not an error. */
export function useDepartments(): { state: LoadState<Department[]>; retry: () => void } {
  return useLoad("departments", loadDepartments);
}

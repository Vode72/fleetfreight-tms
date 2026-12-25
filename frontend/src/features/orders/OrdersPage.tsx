import { useCallback, useEffect, useId, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useSearchParams } from "react-router";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import { hasRole } from "../../auth/roles";
import { useAuth } from "../../auth/useAuth";
import { PHONE_QUERY, useMediaQuery } from "../../layout/useMediaQuery";
import { formatDecimal, formatInteger } from "../registers/format";
import { Pager } from "../registers/RegisterList";
import { useDebouncedValue } from "../registers/useRegisterList";
import "../registers/registers.css";
import { CustomerFilter, type CustomerChoice } from "./CustomerFilter";
import { CopyPanel, type CopySource } from "./CopyPanel";
import { formatKilos, formatPlace, formatWindow } from "./format";
import type { OrderNotice } from "./OrderDetailPage";
import { OrderMarks, StatusBadge } from "./OrderMarks";
import "./orders.css";
import { isPickupPreset, PICKUP_PRESETS, pickupRange, type PickupPreset } from "./pickupRange";
import { ORDER_STATUSES, type OrderStatus } from "./status";
import { useLoad } from "./useLoad";

type OrderListItem = components["schemas"]["OrderListItem"];
type OrderPage = components["schemas"]["OrderPage"];
type LoadType = components["schemas"]["LoadType"];
type Direction = components["schemas"]["OrderDirection"];

const LOAD_TYPES: readonly LoadType[] = ["FTL", "PTL", "LTL"];
const DIRECTIONS: readonly Direction[] = ["export", "import", "domestic", "foreign"];
/** The department filter's value for orders without a department. */
const NO_DEPARTMENT = "none";
export const PAGE_SIZE = 50;
const SEARCH_DELAY_MS = 300;

/** Filters live in the URL, so going back from an order returns to the same list. */
interface Filters {
  statuses: OrderStatus[];
  customer: CustomerChoice | null;
  loadType: LoadType | "";
  /** A department's id, `none` or empty for all. */
  department: string;
  direction: Direction | "";
  pickup: PickupPreset;
  from: string;
  to: string;
  search: string;
  includeClosed: boolean;
  offset: number;
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function readFilters(params: URLSearchParams): Filters {
  // A malformed id from an edited link is dropped instead of failing the list with a 422.
  const rawCustomer = params.get("customer");
  const customerId = rawCustomer && UUID.test(rawCustomer) ? rawCustomer : null;
  const pickup = params.get("pickup");
  const loadType = LOAD_TYPES.find((v) => v === params.get("load_type"));
  const department = params.get("department") ?? "";
  const direction = DIRECTIONS.find((v) => v === params.get("direction"));
  const offset = Number(params.get("offset"));
  const date = (name: string) => {
    const value = params.get(name) ?? "";
    return ISO_DATE.test(value) ? value : "";
  };
  return {
    statuses: ORDER_STATUSES.filter((s) => params.getAll("status").includes(s)),
    customer: customerId ? { id: customerId, name: params.get("customer_name") ?? customerId } : null,
    loadType: loadType ?? "",
    department: department === NO_DEPARTMENT || UUID.test(department) ? department : "",
    direction: direction ?? "",
    pickup: isPickupPreset(pickup) ? pickup : "all",
    from: date("from"),
    to: date("to"),
    search: params.get("q") ?? "",
    includeClosed: params.get("closed") === "1",
    offset: Number.isInteger(offset) && offset > 0 ? offset : 0,
  };
}

function writeFilters(filters: Filters): URLSearchParams {
  const params = new URLSearchParams();
  for (const status of filters.statuses) params.append("status", status);
  if (filters.customer) {
    params.set("customer", filters.customer.id);
    params.set("customer_name", filters.customer.name);
  }
  if (filters.loadType) params.set("load_type", filters.loadType);
  if (filters.department) params.set("department", filters.department);
  if (filters.direction) params.set("direction", filters.direction);
  if (filters.pickup !== "all") params.set("pickup", filters.pickup);
  if (filters.pickup === "custom") {
    if (filters.from) params.set("from", filters.from);
    if (filters.to) params.set("to", filters.to);
  }
  if (filters.search) params.set("q", filters.search);
  if (filters.includeClosed) params.set("closed", "1");
  if (filters.offset) params.set("offset", String(filters.offset));
  return params;
}

/** Orderit (D130, D138): filters, a table that turns into cards on a phone (D81), paging. */
export function OrdersPage() {
  const { t } = useTranslation();
  const { user } = useAuth();
  // A deleted draft comes back here with a notice (router state, OrderDetailPage).
  const notice = (useLocation().state as OrderNotice | null)?.notice;
  const canWrite = hasRole(user, ["admin", "planner"]);
  const [copying, setCopying] = useState<CopySource | null>(null);
  const [params, setParams] = useSearchParams();
  const filters = useMemo(() => readFilters(params), [params]);

  const update = useCallback(
    (change: Partial<Filters>) => {
      // Any filter change starts again from the first page; paging sets its own offset.
      setParams(writeFilters({ ...filters, offset: 0, ...change }), { replace: true });
    },
    [filters, setParams],
  );

  // Search as you type, written to the URL once the user pauses.
  const [searchText, setSearchText] = useState(filters.search);
  const debouncedSearch = useDebouncedValue(searchText.trim(), SEARCH_DELAY_MS);
  useEffect(() => {
    if (debouncedSearch !== filters.search) update({ search: debouncedSearch });
  }, [debouncedSearch, filters.search, update]);

  const query = useMemo(() => {
    // "Today" and the other presets are computed when the query is built, in the user's local day.
    const range = pickupRange(filters.pickup, { pickup_from: filters.from, pickup_to: filters.to });
    return {
      ...(filters.statuses.length ? { status: filters.statuses } : {}),
      ...(filters.customer ? { customer_id: filters.customer.id } : {}),
      ...(filters.loadType ? { load_type: filters.loadType } : {}),
      ...(filters.department === NO_DEPARTMENT
        ? { without_department: true }
        : filters.department
          ? { department_id: filters.department }
          : {}),
      ...(filters.direction ? { direction: filters.direction } : {}),
      ...range,
      ...(filters.search ? { search: filters.search } : {}),
      include_closed: filters.includeClosed,
      limit: PAGE_SIZE,
      offset: filters.offset,
    };
  }, [filters]);
  const queryKey = JSON.stringify(query);

  const loader = useCallback(
    async (signal: AbortSignal): Promise<OrderPage | null> => {
      const { data, error } = await api.GET("/orders", { params: { query }, signal });
      if (error) throw new Error("orders failed");
      return data;
    },
    // queryKey changes exactly when query does
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [queryKey],
  );
  const { state, retry } = useLoad(queryKey, loader);

  return (
    <>
      <div className="order-list-head">
        <h1 className="page-title">{t("orders.title")}</h1>
        {canWrite && (
          <Link to="/orders/new" className="order-new-link">
            {t("orders.newOrder")}
          </Link>
        )}
      </div>
      {notice === "deleted" && (
        <p role="status" className="order-notice">
          {t("orders.notice.deleted")}
        </p>
      )}
      <div className="register-toolbar">
        <div className="register-field">
          <label htmlFor="orders-search">{t("orders.filters.search")}</label>
          <input
            id="orders-search"
            type="search"
            value={searchText}
            maxLength={100}
            placeholder={t("orders.filters.searchHint")}
            onChange={(event) => {
              setSearchText(event.target.value);
            }}
          />
        </div>
        <StatusFilter
          value={filters.statuses}
          searching={filters.search !== ""}
          onChange={(statuses) => {
            update({ statuses });
          }}
        />
        <CustomerFilter
          value={filters.customer}
          onChange={(customer) => {
            update({ customer });
          }}
        />
        <LoadTypeFilter
          value={filters.loadType}
          onChange={(loadType) => {
            update({ loadType });
          }}
        />
        <DepartmentFilter
          value={filters.department}
          onChange={(department) => {
            update({ department });
          }}
        />
        <DirectionFilter
          value={filters.direction}
          onChange={(direction) => {
            update({ direction });
          }}
        />
        <PickupFilter
          preset={filters.pickup}
          from={filters.from}
          to={filters.to}
          onChange={(change) => {
            update(change);
          }}
        />
        {/* A search covers the closed orders too, after the open ones (D138). */}
        {filters.statuses.length === 0 && filters.search !== "" && (
          <p className="order-hint order-search-note">{t("orders.filters.searchCoversClosed")}</p>
        )}
        {filters.statuses.length === 0 && filters.search === "" && (
          <label className="register-check">
            <input
              type="checkbox"
              checked={filters.includeClosed}
              onChange={(event) => {
                update({ includeClosed: event.target.checked });
              }}
            />
            {t("orders.filters.includeClosed")}
          </label>
        )}
      </div>

      {state.status === "loading" && (
        <p role="status" className="muted">
          {t("orders.loading")}
        </p>
      )}
      {state.status === "error" && (
        <div role="alert" className="register-error">
          <span>{t("orders.error")}</span>
          <button type="button" onClick={retry}>
            {t("orders.retry")}
          </button>
        </div>
      )}
      {state.status === "ok" && (
        <>
          <p className="muted register-count" aria-live="polite">
            {t("orders.total", { count: state.data.total })}
          </p>
          {state.data.items.length === 0 ? (
            <p className="muted">{t("orders.empty")}</p>
          ) : (
            <OrderRows
              items={state.data.items}
              onCopy={
                canWrite
                  ? (item) => {
                      setCopying({ ...item, pickup: item.pickup_window, delivery: item.delivery_window });
                    }
                  : undefined
              }
            />
          )}
          <Pager
            total={state.data.total}
            offset={state.data.offset}
            limit={state.data.limit}
            onChange={(offset) => {
              setParams(writeFilters({ ...filters, offset }), { replace: true });
            }}
          />
        </>
      )}
      {copying && (
        <CopyPanel
          source={copying}
          onClose={() => {
            setCopying(null);
          }}
        />
      )}
    </>
  );
}

function useCells() {
  const { t, i18n } = useTranslation();
  const language = i18n.language;
  return useMemo(() => {
    const none = t("orders.none");
    const place = (summary: OrderListItem["pickup"]) => formatPlace(summary) ?? none;
    return {
      code: (item: OrderListItem) => (
        <Link to={`/orders/${item.id}`} className="order-code">
          {item.order_code ?? t("orders.draftCode")}
        </Link>
      ),
      status: (item: OrderListItem) => <StatusBadge status={item.status} />,
      customer: (item: OrderListItem) => item.customer_name,
      match: (item: OrderListItem) =>
        item.match && <span className="order-match">{`${t(`orders.detail.field.${item.match.field}`)}: ${item.match.value}`}</span>,
      department: (item: OrderListItem) => (
        <span className="order-stop">
          <span>
            {item.department?.name ?? none}
            {item.department?.archived && <span className="register-badge">{t("orders.archived")}</span>}
          </span>
          <span className="muted">{item.direction ? t(`orders.direction.${item.direction}`) : none}</span>
        </span>
      ),
      pickup: (item: OrderListItem) => (
        <span className="order-stop">
          <span>{place(item.pickup)}</span>
          <span className="muted">{formatWindow(item.pickup_window, language) ?? none}</span>
        </span>
      ),
      delivery: (item: OrderListItem) => (
        <span className="order-stop">
          <span>{place(item.delivery)}</span>
          <span className="muted">
            {formatWindow(item.delivery_window, language) ?? none}
            {item.delivery_time_type ? ` · ${t(`orders.timeType.${item.delivery_time_type}`)}` : ""}
          </span>
        </span>
      ),
      loadType: (item: OrderListItem) => item.load_type ?? none,
      amounts: (item: OrderListItem) =>
        [
          formatInteger(item.quantity, language) ?? none,
          formatKilos(item.weight_kg, language) ?? none,
          formatDecimal(item.ldm, language) ?? none,
        ].join(" / "),
      marks: (item: OrderListItem) => (
        <OrderMarks adr={item.has_dangerous_goods} thermo={item.has_temperature} hold={item.has_active_hold} />
      ),
    };
  }, [t, language]);
}

/** `onCopy` is left out for a viewer. */
function OrderRows({ items, onCopy }: { items: OrderListItem[]; onCopy?: (item: OrderListItem) => void }) {
  const { t } = useTranslation();
  const phone = useMediaQuery(PHONE_QUERY);
  const cell = useCells();
  const columns = [
    { id: "status", header: t("orders.columns.status"), cell: cell.status },
    { id: "customer", header: t("orders.columns.customer"), cell: cell.customer },
    { id: "department", header: t("orders.columns.department"), cell: cell.department },
    { id: "pickup", header: t("orders.columns.pickup"), cell: cell.pickup },
    { id: "delivery", header: t("orders.columns.delivery"), cell: cell.delivery },
    { id: "loadType", header: t("orders.columns.loadType"), cell: cell.loadType },
    { id: "amounts", header: t("orders.columns.amounts"), cell: cell.amounts, numeric: true },
    { id: "marks", header: t("orders.columns.marks"), cell: cell.marks },
  ];

  const copyButton = (item: OrderListItem) =>
    onCopy && (
      <button
        type="button"
        className="order-copy-button"
        aria-label={item.order_code ? t("orders.copy.rowLabel", { code: item.order_code }) : t("orders.copy.rowLabelDraft", { customer: item.customer_name })}
        onClick={() => {
          onCopy(item);
        }}
      >
        {t("orders.actions.copy")}
      </button>
    );

  if (phone) {
    return (
      <ul className="register-cards" aria-label={t("orders.title")}>
        {items.map((item) => (
          <li key={item.id} className="register-card">
            <h3>
              {cell.code(item)} {cell.status(item)}
            </h3>
            {cell.match(item)}
            <dl>
              {columns
                .filter((c) => c.id !== "status")
                .map((column) => (
                  <div key={column.id}>
                    <dt>{column.header}</dt>
                    <dd>{column.cell(item)}</dd>
                  </div>
                ))}
            </dl>
            {copyButton(item)}
          </li>
        ))}
      </ul>
    );
  }

  return (
    <div className="register-table-wrap">
      <table className="register-table" aria-label={t("orders.title")}>
        <thead>
          <tr>
            <th scope="col">{t("orders.columns.code")}</th>
            {columns.map((column) => (
              <th key={column.id} scope="col" data-numeric={column.numeric ? "" : undefined}>
                {column.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.id}>
              {/* In the first column: the last ones may be behind a sideways scroll. */}
              <th scope="row">
                <span className="order-code-cell">
                  {cell.code(item)}
                  {cell.match(item)}
                  {copyButton(item)}
                </span>
              </th>
              {columns.map((column) => (
                <td key={column.id} data-numeric={column.numeric ? "" : undefined}>
                  {column.cell(item)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Status multi-select: a disclosure with one checkbox per status; none = every non-closed status, or every one in a search. */
function StatusFilter({ value, searching, onChange }: { value: OrderStatus[]; searching: boolean; onChange: (value: OrderStatus[]) => void }) {
  const { t } = useTranslation();
  const summary = value.length === 0 ? t(searching ? "orders.filters.statusEvery" : "orders.filters.statusAll") : t("orders.filters.statusCount", { count: value.length });
  return (
    <div className="register-field">
      <span className="order-filter-label">{t("orders.filters.status")}</span>
      <details className="order-status-filter">
        <summary>{summary}</summary>
        <fieldset>
          <legend className="visually-hidden">{t("orders.filters.status")}</legend>
          {ORDER_STATUSES.map((status) => (
            <label key={status} className="register-check">
              <input
                type="checkbox"
                checked={value.includes(status)}
                onChange={(event) => {
                  onChange(
                    event.target.checked
                      ? ORDER_STATUSES.filter((s) => s === status || value.includes(s))
                      : value.filter((s) => s !== status),
                  );
                }}
              />
              {t(`orders.status.${status}`)}
            </label>
          ))}
          {value.length > 0 && (
            <button
              type="button"
              onClick={() => {
                onChange([]);
              }}
            >
              {t("orders.filters.clearStatus")}
            </button>
          )}
        </fieldset>
      </details>
    </div>
  );
}

function LoadTypeFilter({ value, onChange }: { value: LoadType | ""; onChange: (value: LoadType | "") => void }) {
  const { t } = useTranslation();
  const id = useId();
  return (
    <div className="register-field">
      <label htmlFor={id}>{t("orders.filters.loadType")}</label>
      <select
        id={id}
        value={value}
        onChange={(event) => {
          onChange(LOAD_TYPES.find((v) => v === event.target.value) ?? "");
        }}
      >
        <option value="">{t("orders.filters.all")}</option>
        {LOAD_TYPES.map((loadType) => (
          <option key={loadType} value={loadType}>
            {loadType}
          </option>
        ))}
      </select>
    </div>
  );
}

type DepartmentItem = components["schemas"]["DepartmentItem"];

async function loadAllDepartments(signal: AbortSignal): Promise<DepartmentItem[]> {
  const { data } = await api.GET("/departments", { params: { query: { include_archived: true, limit: 200 } }, signal });
  if (!data) throw new Error("departments failed");
  return data.items;
}

/** Every department, archived ones too: old orders are still found by theirs (D72, D141). */
function DepartmentFilter({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const { t } = useTranslation();
  const id = useId();
  const { state, retry } = useLoad("all-departments", loadAllDepartments);
  const departments = state.status === "ok" ? state.data : [];
  const known = value === "" || value === NO_DEPARTMENT || departments.some((d) => d.id === value);
  return (
    <div className="register-field">
      <label htmlFor={id}>{t("orders.filters.department")}</label>
      <select
        id={id}
        value={value}
        onChange={(event) => {
          onChange(event.target.value);
        }}
      >
        <option value="">{t("orders.filters.all")}</option>
        {/* a filter from the URL stays chosen while the names are not here */}
        {!known && <option value={value}>{state.status === "loading" ? t("departments.loading") : t("orders.filters.departmentUnknown")}</option>}
        {departments.map((d) => (
          <option key={d.id} value={d.id}>
            {d.archived_at ? `${d.name} (${t("orders.archived")})` : d.name}
          </option>
        ))}
        <option value={NO_DEPARTMENT}>{t("orders.filters.departmentNone")}</option>
      </select>
      {state.status === "error" && (
        <span role="alert">
          {t("departments.error")}{" "}
          <button type="button" onClick={retry}>
            {t("orders.retry")}
          </button>
        </span>
      )}
    </div>
  );
}

/** Derived from the countries of the places by the server (D141). */
function DirectionFilter({ value, onChange }: { value: Direction | ""; onChange: (value: Direction | "") => void }) {
  const { t } = useTranslation();
  const id = useId();
  return (
    <div className="register-field">
      <label htmlFor={id}>{t("orders.filters.direction")}</label>
      <select
        id={id}
        value={value}
        onChange={(event) => {
          onChange(DIRECTIONS.find((v) => v === event.target.value) ?? "");
        }}
      >
        <option value="">{t("orders.filters.all")}</option>
        {DIRECTIONS.map((direction) => (
          <option key={direction} value={direction}>
            {t(`orders.direction.${direction}`)}
          </option>
        ))}
      </select>
    </div>
  );
}

function PickupFilter({
  preset,
  from,
  to,
  onChange,
}: {
  preset: PickupPreset;
  from: string;
  to: string;
  onChange: (change: { pickup?: PickupPreset; from?: string; to?: string }) => void;
}) {
  const { t } = useTranslation();
  const id = useId();
  return (
    <>
      <div className="register-field">
        <label htmlFor={`${id}-preset`}>{t("orders.filters.pickup")}</label>
        <select
          id={`${id}-preset`}
          value={preset}
          onChange={(event) => {
            const next = PICKUP_PRESETS.find((p) => p === event.target.value) ?? "all";
            onChange({ pickup: next });
          }}
        >
          {PICKUP_PRESETS.map((p) => (
            <option key={p} value={p}>
              {t(`orders.filters.pickupPreset.${p}`)}
            </option>
          ))}
        </select>
      </div>
      {preset === "custom" && (
        <>
          <div className="register-field">
            <label htmlFor={`${id}-from`}>{t("orders.filters.pickupFrom")}</label>
            <input
              id={`${id}-from`}
              type="date"
              value={from}
              max={to || undefined}
              onChange={(event) => {
                onChange({ from: event.target.value });
              }}
            />
          </div>
          <div className="register-field">
            <label htmlFor={`${id}-to`}>{t("orders.filters.pickupTo")}</label>
            <input
              id={`${id}-to`}
              type="date"
              value={to}
              min={from || undefined}
              onChange={(event) => {
                onChange({ to: event.target.value });
              }}
            />
          </div>
        </>
      )}
    </>
  );
}

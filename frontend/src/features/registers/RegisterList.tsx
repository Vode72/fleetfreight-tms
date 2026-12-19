import { useId, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { PHONE_QUERY, useMediaQuery } from "../../layout/useMediaQuery";
import { useDebouncedValue, useRegisterList, type FetchPage } from "./useRegisterList";

export const PAGE_SIZE = 50;
const SEARCH_DELAY_MS = 300;

export interface Column<T> {
  id: string;
  header: string;
  cell: (item: T) => ReactNode;
  /** Right-aligned in the table (numbers). */
  numeric?: boolean;
}

interface RowBase {
  id: string;
  archived_at?: string | null;
}

interface RegisterListProps<T extends RowBase> {
  /** Accessible name of the table or card list. */
  label: string;
  searchHint: string;
  /** The first column is the row's title (table: row header; phone: card heading). */
  columns: readonly Column<T>[];
  fetchPage: FetchPage<T>;
  /** Changes exactly when `fetchPage` changes, i.e. when the caller's own filters change. */
  filterKey: string;
  /** Extra filters rendered in the toolbar (controlled by the caller). */
  filters?: ReactNode;
  /** Buttons at the end of the toolbar, e.g. "Add truck" (editors only). */
  toolbarActions?: ReactNode;
  /** Buttons for one row, e.g. edit and archive (editors only). */
  rowActions?: (item: T) => ReactNode;
  /** Changing this reloads the current page. */
  refreshKey?: number;
}

/**
 * Register list (rekisterinäkymät): search, "show archived", paging, and a table that
 * turns into cards on a phone (D81). Archived rows (D72) are marked, not hidden, once shown.
 */
export function RegisterList<T extends RowBase>({
  label,
  searchHint,
  columns,
  fetchPage,
  filterKey,
  filters,
  toolbarActions,
  rowActions,
  refreshKey = 0,
}: RegisterListProps<T>) {
  const { t } = useTranslation();
  const searchId = useId();
  const phone = useMediaQuery(PHONE_QUERY);
  const [search, setSearch] = useState("");
  const [includeArchived, setIncludeArchived] = useState(false);
  const debouncedSearch = useDebouncedValue(search.trim(), SEARCH_DELAY_MS);

  // A new search or filter starts again from the first page.
  const pagingKey = JSON.stringify([filterKey, debouncedSearch, includeArchived]);
  const [paging, setPaging] = useState({ key: pagingKey, offset: 0 });
  const offset = paging.key === pagingKey ? paging.offset : 0;

  const { state, retry } = useRegisterList(
    fetchPage,
    filterKey,
    { search: debouncedSearch, include_archived: includeArchived, limit: PAGE_SIZE, offset },
    refreshKey,
  );

  const [titleColumn, ...otherColumns] = columns;

  return (
    <div className="register-list">
      <div className="register-toolbar">
        <div className="register-field">
          <label htmlFor={searchId}>{t("registers.search")}</label>
          <input
            id={searchId}
            type="search"
            value={search}
            placeholder={searchHint}
            maxLength={100}
            onChange={(event) => {
              setSearch(event.target.value);
            }}
          />
        </div>
        {filters}
        <label className="register-check">
          <input
            type="checkbox"
            checked={includeArchived}
            onChange={(event) => {
              setIncludeArchived(event.target.checked);
            }}
          />
          {t("registers.includeArchived")}
        </label>
        {toolbarActions && <div className="register-toolbar-actions">{toolbarActions}</div>}
      </div>

      {state.status === "loading" && (
        <p role="status" className="muted">
          {t("registers.loading")}
        </p>
      )}
      {state.status === "error" && (
        <div role="alert" className="register-error">
          <span>{t("registers.error")}</span>
          <button type="button" onClick={retry}>
            {t("registers.retry")}
          </button>
        </div>
      )}
      {state.status === "ok" && titleColumn && (
        <>
          <p className="muted register-count" aria-live="polite">
            {t("registers.total", { count: state.page.total })}
          </p>
          {state.page.items.length === 0 ? (
            <p className="muted">{t("registers.empty")}</p>
          ) : phone ? (
            <ul className="register-cards" aria-label={label}>
              {state.page.items.map((item) => (
                <li key={item.id} className="register-card" data-archived={item.archived_at ? "" : undefined}>
                  <h3>
                    {titleColumn.cell(item)}
                    {item.archived_at && <span className="register-badge">{t("registers.archived")}</span>}
                  </h3>
                  <dl>
                    {otherColumns.map((column) => (
                      <div key={column.id}>
                        <dt>{column.header}</dt>
                        <dd>{column.cell(item)}</dd>
                      </div>
                    ))}
                  </dl>
                  {rowActions && <div className="register-row-actions">{rowActions(item)}</div>}
                </li>
              ))}
            </ul>
          ) : (
            <div className="register-table-wrap">
              <table className="register-table" aria-label={label}>
                <thead>
                  <tr>
                    {columns.map((column) => (
                      <th key={column.id} scope="col" data-numeric={column.numeric ? "" : undefined}>
                        {column.header}
                      </th>
                    ))}
                    {rowActions && (
                      <th scope="col">
                        <span className="visually-hidden">{t("registers.actions")}</span>
                      </th>
                    )}
                  </tr>
                </thead>
                <tbody>
                  {state.page.items.map((item) => (
                    <tr key={item.id} data-archived={item.archived_at ? "" : undefined}>
                      <th scope="row">
                        {titleColumn.cell(item)}
                        {item.archived_at && <span className="register-badge">{t("registers.archived")}</span>}
                      </th>
                      {otherColumns.map((column) => (
                        <td key={column.id} data-numeric={column.numeric ? "" : undefined}>
                          {column.cell(item)}
                        </td>
                      ))}
                      {rowActions && (
                        <td>
                          <div className="register-row-actions">{rowActions(item)}</div>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <Pager
            total={state.page.total}
            offset={state.page.offset}
            limit={state.page.limit}
            onChange={(next) => {
              setPaging({ key: pagingKey, offset: next });
            }}
          />
        </>
      )}
    </div>
  );
}

export function Pager({
  total,
  offset,
  limit,
  onChange,
}: {
  total: number;
  offset: number;
  limit: number;
  onChange: (offset: number) => void;
}) {
  const { t } = useTranslation();
  if (total <= limit) return null;
  const from = offset + 1;
  const to = Math.min(offset + limit, total);

  return (
    <nav className="register-pager" aria-label={t("registers.pagination")}>
      <button
        type="button"
        disabled={offset === 0}
        onClick={() => {
          onChange(Math.max(0, offset - limit));
        }}
      >
        {t("registers.previous")}
      </button>
      <span>{t("registers.range", { from, to, total })}</span>
      <button
        type="button"
        disabled={to >= total}
        onClick={() => {
          onChange(offset + limit);
        }}
      >
        {t("registers.next")}
      </button>
    </nav>
  );
}

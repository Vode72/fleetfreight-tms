import { useCallback, useId, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import { ContactsPanel } from "../contacts/ContactsSection";
import { ArchiveDialog, useCanArchive, useCanEditRegisters, type ArchiveTarget, type RegisterKind } from "./ArchiveDialog";
import { ContactsButton } from "./CarriersList";
import { formatDecimal, formatInteger, formatRange } from "./format";
import { LoadUnitForm } from "./LoadUnitForm";
import { RegisterList, type Column } from "./RegisterList";
import { TerminalForm } from "./TerminalForm";
import { TruckForm } from "./TruckForm";
import type { FetchPage } from "./useRegisterList";

type TruckItem = components["schemas"]["TruckItem"];
type LoadUnitItem = components["schemas"]["LoadUnitItem"];
type TerminalItem = components["schemas"]["TerminalItem"];
type TruckType = components["schemas"]["TruckType"];
type LoadUnitType = components["schemas"]["LoadUnitType"];
type BodyType = components["schemas"]["BodyType"];

const TRUCK_TYPES: readonly TruckType[] = ["tractor", "rigid_truck"];
const LOAD_UNIT_TYPES: readonly LoadUnitType[] = ["trailer", "fixed_body"];
const BODY_TYPES: readonly BodyType[] = ["curtainsider", "mega", "side_opening", "box", "reefer"];

function useFormat() {
  const { t, i18n } = useTranslation();
  const language = i18n.language;
  return useMemo(() => {
    const none = t("registers.none");
    return {
      decimal: (value: string | null | undefined) => formatDecimal(value, language) ?? none,
      integer: (value: number | null | undefined) => formatInteger(value, language) ?? none,
      range: (min: string | null, max: string | null) => formatRange(min, max, language) ?? none,
      text: (value: string | null | undefined) => (value ? value : none),
      yesNo: (value: boolean) => (value ? t("registers.yes") : t("registers.no")),
      features: (labels: (string | false)[]) => labels.filter(Boolean).join(", ") || none,
    };
  }, [t, language]);
}

/**
 * Editing state of one list: which form or archive question is open, and a key that reloads the
 * list after a save. `editing` is null (nothing open), "new" or a row id.
 */
export function useListEditing(kind: RegisterKind) {
  const { t } = useTranslation();
  const canEdit = useCanEditRegisters();
  const canArchive = useCanArchive(kind);
  const [editing, setEditing] = useState<string | null>(null);
  const [archiveTarget, setArchiveTarget] = useState<ArchiveTarget | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  const saved = useCallback(() => {
    setEditing(null);
    setArchiveTarget(null);
    setRefreshKey((n) => n + 1);
  }, []);

  const rowActions = (item: { id: string; archived_at?: string | null }, label: string, editable: boolean) => (
    <>
      {editable && !item.archived_at && (
        <button
          type="button"
          aria-label={t("registers.form.editRow", { label })}
          onClick={() => {
            setEditing(item.id);
          }}
        >
          {t("registers.form.edit")}
        </button>
      )}
      {canArchive && (
        <button
          type="button"
          aria-label={t(item.archived_at ? "registers.archive.restoreRow" : "registers.archive.archiveRow", { label })}
          onClick={() => {
            setArchiveTarget({ kind, id: item.id, label, archived: Boolean(item.archived_at) });
          }}
        >
          {t(item.archived_at ? "registers.archive.restore" : "registers.archive.archive")}
        </button>
      )}
    </>
  );

  const archiveDialog = archiveTarget && (
    <ArchiveDialog
      target={archiveTarget}
      onDone={saved}
      onClose={() => {
        setArchiveTarget(null);
      }}
    />
  );

  return { canEdit, editing, setEditing, saved, refreshKey, rowActions, archiveDialog };
}

export function AddButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button type="button" className="edit-primary" onClick={onClick}>
      {label}
    </button>
  );
}

/** Select with an "all" option; an empty value means no filter. */
function FilterSelect<V extends string>({
  label,
  allLabel,
  value,
  options,
  optionLabel,
  onChange,
}: {
  label: string;
  allLabel: string;
  value: V | "";
  options: readonly V[];
  optionLabel: (value: V) => string;
  onChange: (value: V | "") => void;
}) {
  const id = useId();
  return (
    <div className="register-field">
      <label htmlFor={id}>{label}</label>
      <select
        id={id}
        value={value}
        onChange={(event) => {
          const next = options.find((option) => option === event.target.value);
          onChange(next ?? "");
        }}
      >
        <option value="">{allLabel}</option>
        {options.map((option) => (
          <option key={option} value={option}>
            {optionLabel(option)}
          </option>
        ))}
      </select>
    </div>
  );
}

export function TrucksList() {
  const { t } = useTranslation();
  const f = useFormat();
  const [type, setType] = useState<TruckType | "">("");
  const edit = useListEditing("trucks");

  const fetchPage = useCallback<FetchPage<TruckItem>>(
    async (query, signal) => {
      const { data } = await api.GET("/trucks", {
        params: { query: { ...query, ...(type ? { type } : {}) } },
        signal,
      });
      return data;
    },
    [type],
  );

  const columns = useMemo<Column<TruckItem>[]>(
    () => [
      { id: "registration", header: t("registers.columns.registration"), cell: (r) => r.registration },
      { id: "type", header: t("registers.columns.type"), cell: (r) => t(`registers.truckType.${r.type}`) },
      { id: "carrier", header: t("registers.columns.carrier"), cell: (r) => r.carrier_name },
      { id: "length", header: t("registers.columns.length"), numeric: true, cell: (r) => f.decimal(r.length_m) },
      {
        id: "maxGross",
        header: t("registers.columns.maxGross"),
        numeric: true,
        cell: (r) => f.integer(r.max_gross_weight_kg),
      },
      {
        id: "maxCombination",
        header: t("registers.columns.maxCombination"),
        numeric: true,
        cell: (r) => f.integer(r.max_combination_weight_kg),
      },
      { id: "axles", header: t("registers.columns.axles"), numeric: true, cell: (r) => f.integer(r.axles) },
      {
        id: "features",
        header: t("registers.columns.features"),
        cell: (r) =>
          f.features([
            r.low_fifth_wheel && t("registers.features.lowFifthWheel"),
            r.drawbar_hitch && t("registers.features.drawbarHitch"),
          ]),
      },
      { id: "home", header: t("registers.columns.home"), cell: (r) => f.text(r.home_location_name) },
    ],
    [t, f],
  );

  return (
    <>
    <RegisterList
      label={t("registers.tabs.trucks")}
      searchHint={t("registers.searchHint.trucks")}
      columns={columns}
      fetchPage={fetchPage}
      filterKey={type}
      refreshKey={edit.refreshKey}
      toolbarActions={
        edit.canEdit && (
          <AddButton
            label={t("registers.form.addTruck")}
            onClick={() => {
              edit.setEditing("new");
            }}
          />
        )
      }
      rowActions={edit.canEdit ? (r) => edit.rowActions(r, r.registration, true) : undefined}
      filters={
        <FilterSelect
          label={t("registers.filters.type")}
          allLabel={t("registers.filters.allTypes")}
          value={type}
          options={TRUCK_TYPES}
          optionLabel={(value) => t(`registers.truckType.${value}`)}
          onChange={setType}
        />
      }
    />
    {edit.editing && (
      <TruckForm
        truckId={edit.editing === "new" ? null : edit.editing}
        onSaved={edit.saved}
        onClose={() => {
          edit.setEditing(null);
        }}
      />
    )}
    {edit.archiveDialog}
    </>
  );
}

export function LoadUnitsList() {
  const { t } = useTranslation();
  const f = useFormat();
  const [type, setType] = useState<LoadUnitType | "">("");
  const [bodyType, setBodyType] = useState<BodyType | "">("");
  const edit = useListEditing("loadUnits");

  const fetchPage = useCallback<FetchPage<LoadUnitItem>>(
    async (query, signal) => {
      const { data } = await api.GET("/load-units", {
        params: {
          query: { ...query, ...(type ? { type } : {}), ...(bodyType ? { body_type: bodyType } : {}) },
        },
        signal,
      });
      return data;
    },
    [type, bodyType],
  );

  const columns = useMemo<Column<LoadUnitItem>[]>(
    () => [
      { id: "registration", header: t("registers.columns.registration"), cell: (r) => r.registration },
      { id: "type", header: t("registers.columns.type"), cell: (r) => t(`registers.loadUnitType.${r.type}`) },
      { id: "bodyType", header: t("registers.columns.bodyType"), cell: (r) => t(`registers.bodyType.${r.body_type}`) },
      { id: "truck", header: t("registers.columns.truck"), cell: (r) => f.text(r.truck_registration) },
      { id: "carrier", header: t("registers.columns.carrier"), cell: (r) => r.carrier_name },
      {
        id: "internalLength",
        header: t("registers.columns.internalLength"),
        numeric: true,
        cell: (r) => f.decimal(r.internal_length_m),
      },
      { id: "ldm", header: t("registers.columns.ldm"), numeric: true, cell: (r) => f.decimal(r.ldm) },
      { id: "pallets", header: t("registers.columns.pallets"), numeric: true, cell: (r) => f.integer(r.pallet_places) },
      {
        id: "maxGross",
        header: t("registers.columns.maxGross"),
        numeric: true,
        cell: (r) => f.integer(r.max_gross_weight_kg),
      },
      {
        id: "features",
        header: t("registers.columns.features"),
        cell: (r) =>
          f.features([
            r.tail_lift && t("registers.features.tailLift"),
            r.side_doors && t("registers.features.sideDoors"),
          ]),
      },
      { id: "ownership", header: t("registers.columns.ownership"), cell: (r) => t(`registers.ownership.${r.ownership}`) },
    ],
    [t, f],
  );

  return (
    <>
    <RegisterList
      label={t("registers.tabs.loadUnits")}
      searchHint={t("registers.searchHint.loadUnits")}
      columns={columns}
      fetchPage={fetchPage}
      filterKey={`${type}|${bodyType}`}
      refreshKey={edit.refreshKey}
      toolbarActions={
        edit.canEdit && (
          <AddButton
            label={t("registers.form.addLoadUnit")}
            onClick={() => {
              edit.setEditing("new");
            }}
          />
        )
      }
      rowActions={edit.canEdit ? (r) => edit.rowActions(r, r.registration, true) : undefined}
      filters={
        <>
          <FilterSelect
            label={t("registers.filters.type")}
            allLabel={t("registers.filters.allTypes")}
            value={type}
            options={LOAD_UNIT_TYPES}
            optionLabel={(value) => t(`registers.loadUnitType.${value}`)}
            onChange={setType}
          />
          <FilterSelect
            label={t("registers.filters.bodyType")}
            allLabel={t("registers.filters.allBodyTypes")}
            value={bodyType}
            options={BODY_TYPES}
            optionLabel={(value) => t(`registers.bodyType.${value}`)}
            onChange={setBodyType}
          />
        </>
      }
    />
    {edit.editing && (
      <LoadUnitForm
        unitId={edit.editing === "new" ? null : edit.editing}
        onSaved={edit.saved}
        onClose={() => {
          edit.setEditing(null);
        }}
      />
    )}
    {edit.archiveDialog}
    </>
  );
}

const fetchTerminals: FetchPage<TerminalItem> = async (query, signal) => {
  const { data } = await api.GET("/terminals", { params: { query }, signal });
  return data;
};

export function TerminalsList() {
  const { t } = useTranslation();
  const f = useFormat();
  const edit = useListEditing("terminals");
  const [reading, setReading] = useState<TerminalItem | null>(null);

  const columns = useMemo<Column<TerminalItem>[]>(
    () => [
      { id: "name", header: t("registers.columns.name"), cell: (r) => r.name },
      { id: "city", header: t("registers.columns.city"), cell: (r) => f.text(r.city) },
      { id: "country", header: t("registers.columns.country"), cell: (r) => r.country },
      { id: "docks", header: t("registers.columns.docks"), numeric: true, cell: (r) => f.integer(r.loading_docks) },
      { id: "coldStorage", header: t("registers.columns.coldStorage"), cell: (r) => f.yesNo(r.cold_storage) },
      {
        id: "temperature",
        header: t("registers.columns.temperature"),
        cell: (r) => f.range(r.temperature_min, r.temperature_max),
      },
      {
        id: "reeferPlugs",
        header: t("registers.columns.reeferPlugs"),
        numeric: true,
        cell: (r) => f.integer(r.reefer_plug_count),
      },
      {
        id: "location",
        header: t("registers.columns.location"),
        // D101: missing coordinates are shown, never guessed.
        cell: (r) =>
          r.has_coordinates ? f.yesNo(true) : <span className="register-warning">{t("registers.locationMissing")}</span>,
      },
    ],
    [t, f],
  );

  return (
    <>
    <RegisterList
      label={t("registers.tabs.terminals")}
      searchHint={t("registers.searchHint.terminals")}
      columns={columns}
      fetchPage={fetchTerminals}
      filterKey=""
      refreshKey={edit.refreshKey}
      toolbarActions={
        edit.canEdit && (
          <AddButton
            label={t("registers.form.addTerminal")}
            onClick={() => {
              edit.setEditing("new");
            }}
          />
        )
      }
      rowActions={(r) => (
        <>
          {edit.canEdit && edit.rowActions(r, r.name, true)}
          {/* The contacts are part of the form; without it they are read on their own. */}
          {(!edit.canEdit || r.archived_at) && (
            <ContactsButton
              label={r.name}
              onClick={() => {
                setReading(r);
              }}
            />
          )}
        </>
      )}
    />
    {reading && (
      <ContactsPanel
        name={reading.name}
        subject={{ location_id: reading.id }}
        onClose={() => {
          setReading(null);
        }}
      />
    )}
    {edit.editing && (
      <TerminalForm
        terminalId={edit.editing === "new" ? null : edit.editing}
        onSaved={edit.saved}
        onClose={() => {
          edit.setEditing(null);
        }}
      />
    )}
    {edit.archiveDialog}
    </>
  );
}

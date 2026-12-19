import type { TFunction } from "i18next";
import { useId, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { Tabs } from "../../layout/Tabs";
import { TABLET_QUERY, useMediaQuery } from "../../layout/useMediaQuery";
import { formatDecimal, formatInteger } from "../registers/format";
import { MAP_START, ParkingMap } from "./ParkingMap";
import {
  COUNTRIES,
  EMPTY_FILTERS,
  EU_SSPA_LEVELS,
  formatMoney,
  RADII_KM,
  SERVICES,
  TAPA_PSR_LEVELS,
  useParkingSearch,
  type ParkingFilters,
  type ParkingItem,
  type SearchState,
} from "./parkingsApi";
import "../registers/registers.css";
import "./parkings.css";

/**
 * Turvaparkit (D114, part 1): search secure truck parking by certificate, services and distance,
 * on a map and in a list. Read-only for every role. On a tablet or phone the map and the list
 * are tabs (D81).
 */
export function ParkingsPage() {
  const { t } = useTranslation();
  const compact = useMediaQuery(TABLET_QUERY);
  const [filters, setFilters] = useState<ParkingFilters>(EMPTY_FILTERS);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [radiusKm, setRadiusKm] = useState(100);
  // Last map centre; before the map has been shown (phone list tab) the map's start point.
  const centre = useRef(MAP_START);
  const { state, retry } = useParkingSearch(filters);
  const items = state.status === "ok" ? state.result.items : [];
  const selected = items.find((i) => i.id === selectedId);

  function update(patch: Partial<ParkingFilters>) {
    setFilters((current) => ({ ...current, ...patch }));
  }

  function searchAroundCentre() {
    update({
      point: { lat: centre.current.lat.toFixed(4), lon: centre.current.lon.toFixed(4), radiusKm },
    });
  }

  const map = (
    <ParkingMap
      items={items}
      selectedId={selectedId}
      onSelect={setSelectedId}
      point={filters.point}
      onCentreChange={(lat, lon) => {
        centre.current = { lat, lon };
      }}
    />
  );
  const list = <ResultList state={state} retry={retry} selectedId={selectedId} onSelect={setSelectedId} />;

  return (
    <>
      <h1 className="page-title">{t("parkings.title")}</h1>
      <Filters filters={filters} update={update} startOpen={!compact} />
      <div className="parking-distance">
        <label className="parking-field">
          <span>{t("parkings.radius")}</span>
          <select
            value={radiusKm}
            onChange={(event) => {
              setRadiusKm(Number(event.target.value));
            }}
          >
            {RADII_KM.map((km) => (
              <option key={km} value={km}>
                {t("parkings.km", { value: km })}
              </option>
            ))}
          </select>
        </label>
        <button type="button" onClick={searchAroundCentre}>
          {t("parkings.searchAroundCentre")}
        </button>
        {filters.point && (
          <>
            <span className="muted">
              {t("parkings.pointActive", {
                lat: filters.point.lat,
                lon: filters.point.lon,
                radius: filters.point.radiusKm,
              })}
            </span>
            <button
              type="button"
              onClick={() => {
                update({ point: null });
              }}
            >
              {t("parkings.clearPoint")}
            </button>
          </>
        )}
      </div>
      {compact ? (
        <Tabs
          label={t("parkings.viewLabel")}
          tabs={[
            { id: "list", label: t("parkings.tabs.list"), panel: list },
            {
              id: "map",
              label: t("parkings.tabs.map"),
              panel: (
                <>
                  {map}
                  {selected && (
                    <ul className="parking-cards parking-selected">
                      <ParkingCard item={selected} selected onSelect={() => undefined} />
                    </ul>
                  )}
                </>
              ),
            },
          ]}
        />
      ) : (
        <div className="parking-layout">
          {map}
          {list}
        </div>
      )}
    </>
  );
}

function Filters({
  filters,
  update,
  startOpen,
}: {
  filters: ParkingFilters;
  update: (p: Partial<ParkingFilters>) => void;
  /** Open on a desktop; on a tablet or phone the filters start folded to leave room for results. */
  startOpen: boolean;
}) {
  const { t } = useTranslation();
  const legendId = useId();

  function toggleService(service: (typeof SERVICES)[number], on: boolean) {
    update({
      services: on ? [...filters.services, service] : filters.services.filter((s) => s !== service),
    });
  }

  return (
    <details className="parking-filters" open={startOpen}>
      <summary>{t("parkings.filters")}</summary>
      <div className="parking-filter-grid">
        <label className="parking-field">
          <span>{t("parkings.euSspaMin")}</span>
          <select
            value={filters.euSspaMin}
            onChange={(e) => {
              update({ euSspaMin: e.target.value as ParkingFilters["euSspaMin"] });
            }}
          >
            <option value="">{t("parkings.any")}</option>
            {EU_SSPA_LEVELS.map((level) => (
              <option key={level} value={level}>
                {t(`parkings.levels.${level}`)}
              </option>
            ))}
          </select>
        </label>
        <label className="parking-field">
          <span>{t("parkings.tapaPsrMin")}</span>
          <select
            value={filters.tapaPsrMin}
            onChange={(e) => {
              update({ tapaPsrMin: e.target.value as ParkingFilters["tapaPsrMin"] });
            }}
          >
            <option value="">{t("parkings.any")}</option>
            {TAPA_PSR_LEVELS.map((level) => (
              <option key={level} value={level}>
                {t(`parkings.levels.${level}`)}
              </option>
            ))}
          </select>
        </label>
        <label className="parking-field">
          <span>{t("parkings.country")}</span>
          <select
            value={filters.country}
            onChange={(e) => {
              update({ country: e.target.value });
            }}
          >
            <option value="">{t("parkings.any")}</option>
            {COUNTRIES.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>
        <label className="parking-field">
          <span>{t("parkings.minReeferPlugs")}</span>
          <input
            type="number"
            min={1}
            inputMode="numeric"
            value={filters.minReeferPlugs}
            onChange={(e) => {
              update({ minReeferPlugs: e.target.value });
            }}
          />
        </label>
        <label className="parking-field">
          <span>{t("parkings.minSpaces")}</span>
          <input
            type="number"
            min={1}
            inputMode="numeric"
            value={filters.minSpaces}
            onChange={(e) => {
              update({ minSpaces: e.target.value });
            }}
          />
        </label>
        <label className="parking-field">
          <span>{t("parkings.on")}</span>
          <input
            type="date"
            value={filters.on}
            onChange={(e) => {
              // Without a first day the last day has no meaning; clear it so it does not return later.
              update(e.target.value ? { on: e.target.value } : { on: "", onUntil: "" });
            }}
          />
        </label>
        <label className="parking-field">
          <span>{t("parkings.onUntil")}</span>
          <input
            type="date"
            value={filters.onUntil}
            min={filters.on || undefined}
            disabled={!filters.on}
            onChange={(e) => {
              update({ onUntil: e.target.value });
            }}
          />
        </label>
      </div>
      <fieldset className="parking-checks" aria-labelledby={legendId}>
        <legend id={legendId}>{t("parkings.servicesAndFeatures")}</legend>
        {SERVICES.map((service) => (
          <label key={service} className="register-check">
            <input
              type="checkbox"
              checked={filters.services.includes(service)}
              onChange={(e) => {
                toggleService(service, e.target.checked);
              }}
            />
            {t(`parkings.services.${service}`)}
          </label>
        ))}
        {(["trailerDrop", "adr", "bookable"] as const).map((flag) => (
          <label key={flag} className="register-check">
            <input
              type="checkbox"
              checked={filters[flag]}
              onChange={(e) => {
                update({ [flag]: e.target.checked });
              }}
            />
            {t(`parkings.flags.${flag}`)}
          </label>
        ))}
      </fieldset>
    </details>
  );
}

function ResultList({
  state,
  retry,
  selectedId,
  onSelect,
}: {
  state: SearchState;
  retry: () => void;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const { t } = useTranslation();

  if (state.status === "loading")
    return (
      <p role="status" className="muted">
        {t("parkings.loading")}
      </p>
    );
  if (state.status === "invalid")
    return (
      <p role="alert" className="register-error">
        {t("parkings.invalid")}
      </p>
    );
  if (state.status === "error")
    return (
      <div role="alert" className="register-error">
        <span>{t("parkings.error")}</span>
        <button type="button" onClick={retry}>
          {t("registers.retry")}
        </button>
      </div>
    );

  const { items, total, unknown_count: unknown } = state.result;
  return (
    <section className="parking-results" aria-label={t("parkings.results")}>
      <p className="muted" aria-live="polite">
        {t("parkings.total", { count: total })}
        {items.length < total && ` ${t("parkings.shownFirst", { count: items.length })}`}
      </p>
      {unknown > 0 && <p className="parking-unknown">{t("parkings.unknownCount", { count: unknown })}</p>}
      {items.length === 0 ? (
        <p className="muted">{t("parkings.empty")}</p>
      ) : (
        <ul className="parking-cards">
          {items.map((item) => (
            <ParkingCard
              key={item.id}
              item={item}
              selected={item.id === selectedId}
              onSelect={() => {
                onSelect(item.id);
              }}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

function yesNo(value: boolean | null, t: TFunction): string {
  if (value === null) return t("parkings.unknown");
  return value ? t("parkings.yes") : t("parkings.no");
}

function ParkingCard({ item, selected, onSelect }: { item: ParkingItem; selected: boolean; onSelect: () => void }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const unknown = t("parkings.unknown");
  const rows: [string, ReactNode][] = [
    [t("parkings.fields.spaces"), formatInteger(item.spaces, lang) ?? unknown],
    [t("parkings.fields.reeferPlugs"), formatInteger(item.reefer_plug_count, lang) ?? unknown],
    [t("parkings.fields.trailerDrop"), yesNo(item.trailer_drop_allowed, t)],
    [t("parkings.fields.adr"), yesNo(item.adr_vehicles_allowed, t)],
    [
      t("parkings.fields.booking"),
      item.booking_required
        ? t("parkings.bookingRequired")
        : item.booking_possible
          ? t("parkings.bookingPossible")
          : t("parkings.no"),
    ],
    [
      t("parkings.fields.nightPrice"),
      item.night_price && item.price_currency ? formatMoney(item.night_price, item.price_currency, lang) : unknown,
    ],
    [
      t("parkings.fields.countryRisk"),
      item.country_risk_level === null
        ? t("parkings.riskUnknown")
        : t("parkings.riskLevel", { level: item.country_risk_level }),
    ],
  ];
  return (
    <li className="parking-card" data-selected={selected ? "" : undefined}>
      <h3>
        <button type="button" className="parking-name" aria-pressed={selected} onClick={onSelect}>
          {item.name}
        </button>
      </h3>
      <p className="muted">
        {[item.city, item.country].filter(Boolean).join(", ")}
        {item.distance_km !== null &&
          ` · ${t("parkings.distance", { value: formatDecimal(item.distance_km, lang) })}`}
        {!item.has_coordinates && <span className="register-badge">{t("parkings.locationMissing")}</span>}
      </p>
      <p className="parking-certs">
        {item.certificates.length === 0 ? (
          <span className="muted">{t("parkings.noCertificate")}</span>
        ) : (
          item.certificates.map((c) => (
            <span
              key={c.scheme}
              className="parking-cert"
              data-matched={item.matched_schemes.includes(c.scheme) ? "" : undefined}
            >
              {t(`parkings.schemes.${c.scheme}`)} {t(`parkings.levels.${c.level}`)}
            </span>
          ))
        )}
      </p>
      <dl>
        {rows.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {item.services.length > 0 && (
        <p className="parking-services">{item.services.map((s) => t(`parkings.services.${s}`)).join(" · ")}</p>
      )}
    </li>
  );
}

import { useCallback, useMemo, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import { PHONE_QUERY, useMediaQuery } from "../../layout/useMediaQuery";
import { formatDecimal, formatInteger, formatRange } from "../registers/format";
import "../registers/registers.css";
import { formatDate, formatWindow } from "./format";
import { fieldLabel, findingLabel, payerWarningLabel } from "./labels";
import { OrderHistory } from "./OrderHistory";
import { OrderMarks, StatusBadge } from "./OrderMarks";
import "./orders.css";
import { useLoad } from "./useLoad";

type OrderDetail = components["schemas"]["OrderDetail"];
type NamedRef = components["schemas"]["NamedRef"];
type PlaceRef = components["schemas"]["PlaceRef"];
type Finding = components["schemas"]["Finding"];
type OrderLine = components["schemas"]["OrderLineOut"];

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * Orderin avausnäkymä, read only (D130 thin v1, 2C-1c-1): header with marks, findings panel and
 * the sections Basics, Pickup and delivery, Goods and History on one page. Editing and the
 * actions (confirm, copy, cancel, delete) come with the form in 2C-1c-2.
 */
export function OrderDetailPage() {
  const { t } = useTranslation();
  const { orderId = "" } = useParams();
  const valid = UUID.test(orderId);

  const loader = useCallback(
    async (signal: AbortSignal): Promise<OrderDetail | null> => {
      if (!valid) return null;
      const { data, response } = await api.GET("/orders/{order_id}", {
        params: { path: { order_id: orderId } },
        signal,
      });
      if (response.status === 404) return null;
      if (!data) throw new Error("order failed");
      return data;
    },
    [orderId, valid],
  );
  const { state, retry } = useLoad(orderId, loader);

  return (
    <div className="order-detail">
      <Link to="/orders" className="order-back">
        {t("orders.detail.back")}
      </Link>
      {state.status === "loading" && (
        <p role="status" className="muted">
          {t("orders.detail.loading")}
        </p>
      )}
      {state.status === "error" &&
        (state.notFound ? (
          <p role="alert">{t("orders.detail.notFound")}</p>
        ) : (
          <div role="alert" className="register-error">
            <span>{t("orders.detail.error")}</span>
            <button type="button" onClick={retry}>
              {t("orders.retry")}
            </button>
          </div>
        ))}
      {state.status === "ok" && <OrderView order={state.data} />}
    </div>
  );
}

function useFormat() {
  const { t, i18n } = useTranslation();
  const language = i18n.language;
  return useMemo(() => {
    const none = t("orders.none");
    return {
      none,
      text: (value: string | null | undefined) => (value ? value : none),
      decimal: (value: string | null | undefined) => formatDecimal(value, language) ?? none,
      integer: (value: number | null | undefined) => formatInteger(value, language) ?? none,
      yesNo: (value: boolean) => (value ? t("orders.detail.yes") : t("orders.detail.no")),
      dateTime: (value: string | null) =>
        value
          ? new Intl.DateTimeFormat(language, { dateStyle: "short", timeStyle: "short" }).format(new Date(value))
          : none,
      date: (value: string | null) => (value ? formatDate(value, language) : none),
      window: (value: OrderDetail["pickup"]) => formatWindow(value, language) ?? none,
      range: (min: string | null, max: string | null) => formatRange(min, max, language) ?? none,
    };
  }, [t, language]);
}

/** A name with the archived mark (D72); an archived row keeps its name on the order. */
function Name({ value }: { value: NamedRef | null | undefined }) {
  const { t } = useTranslation();
  if (!value) return <>{t("orders.none")}</>;
  return (
    <>
      {value.name}
      {value.archived && <span className="register-badge">{t("orders.archived")}</span>}
    </>
  );
}

function Place({ value }: { value: PlaceRef | null }) {
  const { t } = useTranslation();
  if (!value) return <>{t("orders.none")}</>;
  return (
    <>
      <Name value={value} />
      <span className="muted">{` · ${[value.city, value.country].filter(Boolean).join(", ")}`}</span>
    </>
  );
}

function Fields({ items }: { items: [label: string, value: ReactNode][] }) {
  return (
    <dl className="order-fields">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section className="order-section" aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      {children}
    </section>
  );
}

function OrderView({ order }: { order: OrderDetail }) {
  const { t } = useTranslation();
  const f = useFormat();
  const { names } = order;
  const label = (field: string) => fieldLabel(t, field);
  const instruction = (text: string | null, visibility: OrderDetail["pickup_instruction_visibility"]) =>
    text ? `${text} (${t(`orders.visibility.${visibility}`)})` : f.none;

  return (
    <>
      <header className="order-header">
        <h1 className="page-title">{order.order_code ?? t("orders.detail.draftTitle")}</h1>
        <div className="order-header-marks">
          <StatusBadge status={order.status} />
          {order.load_type && <span className="order-chip" data-tone="neutral">{order.load_type}</span>}
          <OrderMarks
            adr={order.dangerous_goods.length > 0}
            thermo={order.temperature !== null}
            hold={order.holds.length > 0}
          />
        </div>
        <p className="muted order-header-meta">
          <Name value={names.customer} />
          {order.copied_from && (
            <>
              {" · "}
              <Link to={`/orders/${order.copied_from.id}`}>
                {order.copied_from.order_code
                  ? t("orders.detail.copiedFrom", { code: order.copied_from.order_code })
                  : t("orders.detail.copiedFromDraft")}
              </Link>
            </>
          )}
        </p>
      </header>

      <FindingsPanel order={order} />

      <Section id="order-basics" title={t("orders.detail.sections.basics")}>
        <Fields
          items={[
            [label("order_type"), t(`orders.orderType.${order.order_type}`)],
            [label("load_type"), f.text(order.load_type)],
            [label("customer_id"), <Name key="c" value={names.customer} />],
            [label("contact_id"), <Name key="ct" value={names.contact} />],
            [
              label("payer_customer_id"),
              <span key="p">
                <Name value={names.payer} />
                {names.payer && <span className="muted">{` (${t(`orders.payerSource.${order.payer_source}`)})`}</span>}
              </span>,
            ],
            [label("shipper_customer_id"), <Name key="s" value={names.shipper} />],
            [label("consignee_customer_id"), <Name key="cn" value={names.consignee} />],
            [label("customer_reference"), f.text(order.customer_reference)],
            [label("po_number"), f.text(order.po_number)],
            [label("freight_terms"), order.freight_terms ? t(`orders.freightTerms.${order.freight_terms}`) : f.none],
            [label("incoterms"), f.text(order.incoterms)],
            [label("source"), t(`orders.source.${order.source}`)],
            [label("confirmed_at"), f.dateTime(order.confirmed_at)],
            ...(order.quote_valid_until ? [[label("quote_valid_until"), f.date(order.quote_valid_until)] as [string, ReactNode]] : []),
            ...(order.cancel_reason ? [[label("cancel_reason"), order.cancel_reason] as [string, ReactNode]] : []),
            ...(order.reject_reason ? [[label("reject_reason"), order.reject_reason] as [string, ReactNode]] : []),
            [label("note_internal"), f.text(order.note_internal)],
            [label("note_carrier"), f.text(order.note_carrier)],
            [label("note_freight_exchange"), f.text(order.note_freight_exchange)],
          ]}
        />
      </Section>

      <Section id="order-stops" title={t("orders.detail.sections.pickupDelivery")}>
        <div className="order-stops">
          <div>
            <h3>{t("orders.columns.pickup")}</h3>
            <Fields
              items={[
                [label("pickup_location_id"), <Place key="p" value={names.pickup_location} />],
                [label("pickup_window"), <Window key="w" text={f.window(order.pickup)} place={names.pickup_location} />],
                [label("pickup_reference"), f.text(order.pickup_reference)],
                [label("pickup_instruction"), instruction(order.pickup_instruction, order.pickup_instruction_visibility)],
              ]}
            />
          </div>
          <div>
            <h3>{t("orders.columns.delivery")}</h3>
            <Fields
              items={[
                [label("delivery_location_id"), <Place key="p" value={names.delivery_location} />],
                [label("delivery_window"), <Window key="w" text={f.window(order.delivery)} place={names.delivery_location} />],
                [
                  label("delivery_time_type"),
                  order.delivery_time_type ? t(`orders.timeType.${order.delivery_time_type}`) : f.none,
                ],
                [label("delivery_reference"), f.text(order.delivery_reference)],
                [
                  label("delivery_instruction"),
                  instruction(order.delivery_instruction, order.delivery_instruction_visibility),
                ],
              ]}
            />
          </div>
        </div>
      </Section>

      <Section id="order-goods" title={t("orders.detail.sections.goods")}>
        <GoodsSection order={order} />
      </Section>

      <Section id="order-history" title={t("orders.detail.sections.history")}>
        <OrderHistory order={order} />
      </Section>
    </>
  );
}

/** A window with the place's time zone: windows are local times at the location (D80). */
function Window({ text, place }: { text: string; place: PlaceRef | null }) {
  const { t } = useTranslation();
  return (
    <>
      {text}
      {place && <span className="order-hint">{t("orders.detail.timezoneNote", { timezone: place.timezone })}</span>}
    </>
  );
}

function FindingList({ title, findings }: { title: string; findings: Finding[] }) {
  const { t } = useTranslation();
  if (findings.length === 0) return null;
  return (
    <div>
      <h3>{title}</h3>
      <ul>
        {findings.map((finding, index) => (
          <li key={`${finding.code}-${finding.path ?? ""}-${String(index)}`}>
            {findingLabel(t, finding.code)}
            {finding.detail && <span className="muted">{` · ${finding.detail}`}</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Findings panel (D130): blocking findings, warnings, active holds and the payer suggestion. */
function FindingsPanel({ order }: { order: OrderDetail }) {
  const { t } = useTranslation();
  const blocking = order.findings.filter((x) => x.severity === "blocking");
  const warnings = order.findings.filter((x) => x.severity === "warning");
  const suggestion = order.payer_suggestion;
  const { names } = order;
  const suggested = suggestion
    ? [names.customer, names.payer, names.shipper, names.consignee].find((n) => n?.id === suggestion.customer_id)
    : undefined;

  return (
    <Section id="order-findings" title={t("orders.detail.sections.findings")}>
      {blocking.length === 0 && warnings.length === 0 && order.holds.length === 0 && (
        <p className="muted">{t("orders.detail.noFindings")}</p>
      )}
      <div className="order-findings">
        <div className="order-findings-group" data-tone="severity-red" hidden={blocking.length === 0}>
          <FindingList title={t("orders.detail.blocking")} findings={blocking} />
        </div>
        <div className="order-findings-group" data-tone="severity-orange" hidden={warnings.length === 0}>
          <FindingList title={t("orders.detail.warnings")} findings={warnings} />
        </div>
        {order.holds.length > 0 && (
          <div className="order-findings-group" data-tone="severity-red">
            <h3>{t("orders.detail.holds")}</h3>
            <ul>
              {order.holds.map((hold) => (
                <li key={hold.id}>
                  {t("orders.detail.holdLine", {
                    type: t(`orders.detail.holdType.${hold.hold_type}`),
                    category: t(`orders.detail.holdCategory.${hold.category}`),
                    origin: t(`orders.detail.holdOrigin.${hold.origin}`),
                  })}
                  <span className="muted">{` · ${hold.reason}`}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
      {suggestion && (
        <p className="order-payer-suggestion">
          <strong>{t("orders.detail.payerSuggestion")}: </strong>
          {suggested ? <Name value={suggested} /> : suggestion.customer_id}
          <span className="muted">{` (${t(`orders.detail.payerBasis.${suggestion.basis}`)})`}</span>
          {suggestion.notes.map((note) => (
            <span key={note.warning} className="order-hint">
              {payerWarningLabel(t, note.warning)}
              {note.detail ? ` · ${note.detail}` : ""}
            </span>
          ))}
        </p>
      )}
    </Section>
  );
}

function GoodsSection({ order }: { order: OrderDetail }) {
  const { t } = useTranslation();
  const f = useFormat();
  const phone = useMediaQuery(PHONE_QUERY);
  const label = (field: string) => fieldLabel(t, field);
  const m = order.metrics;
  const requirements = (
    ["tail_lift", "xl_certified", "coil_well", "tir_cable", "top_loading", "customs_required"] as const
  )
    .filter((name) => order[name])
    .map(label);

  const lineFields = (line: OrderLine): [string, ReactNode][] => [
    [label("description"), f.text(line.description)],
    [
      label("quantity"),
      line.quantity === null
        ? f.none
        : `${f.integer(line.quantity)}${line.package_type ? ` ${line.package_type}` : ""}${
            line.inner_quantity !== null ? ` (${f.integer(line.inner_quantity)} ${line.inner_package_type ?? ""})`.trimEnd() : ""
          }`,
    ],
    [label("pallet_type"), line.pallet_type ? t(`orders.palletType.${line.pallet_type}`) : f.none],
    [
      label("dimensions"),
      line.length_cm === null && line.width_cm === null && line.height_cm === null
        ? f.none
        : [line.length_cm, line.width_cm, line.height_cm].map((v) => f.integer(v)).join(" × "),
    ],
    [label("weight_kg"), f.decimal(line.weight_kg)],
    [label("ldm"), f.decimal(line.ldm)],
    [label("pallet_places"), f.integer(line.pallet_places)],
    [label("stackable"), f.yesNo(line.stackable)],
    [label("marks"), f.text(line.marks)],
  ];

  return (
    <>
      <Fields
        items={[
          [label("goods_category"), order.goods_category ? t(`orders.goodsCategory.${order.goods_category}`) : f.none],
          [
            label("high_value_category"),
            order.high_value_category ? t(`orders.highValueCategory.${order.high_value_category}`) : f.none,
          ],
          [label("requirements"), requirements.length ? requirements.join(", ") : f.none],
          // Money stays the API's decimal string (CLAUDE.md rule 3): no float conversion.
          [
            label("declared_value"),
            order.declared_value ? `${order.declared_value.amount} ${order.declared_value.currency}` : f.none,
          ],
        ]}
      />

      <h3>{t("orders.detail.lines")}</h3>
      {order.lines.length === 0 ? (
        <p className="muted">{t("orders.detail.noLines")}</p>
      ) : phone ? (
        <ul className="register-cards" aria-label={t("orders.detail.lines")}>
          {order.lines.map((line) => (
            <li key={line.id} className="register-card">
              <h4>{`${label("line_no")} ${String(line.line_no)}`}</h4>
              <Fields items={lineFields(line)} />
            </li>
          ))}
        </ul>
      ) : (
        <div className="register-table-wrap">
          <table className="register-table" aria-label={t("orders.detail.lines")}>
            <thead>
              <tr>
                <th scope="col">{label("line_no")}</th>
                {lineFields(order.lines[0] as OrderLine).map(([header]) => (
                  <th key={header} scope="col">
                    {header}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {order.lines.map((line) => (
                <tr key={line.id}>
                  <th scope="row">{line.line_no}</th>
                  {lineFields(line).map(([header, value]) => (
                    <td key={header}>{value}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <h3>{t("orders.detail.totals")}</h3>
      <Fields
        items={[
          [t("orders.detail.metrics.quantity"), f.integer(m.quantity)],
          [t("orders.detail.metrics.actual_weight_kg"), f.decimal(m.actual_weight_kg)],
          [t("orders.detail.metrics.ldm"), f.decimal(m.ldm)],
          [t("orders.detail.metrics.volume_m3"), f.decimal(m.volume_m3)],
          [t("orders.detail.metrics.pallet_places"), f.integer(m.pallet_places)],
          [t("orders.detail.metrics.chargeable_weight_kg"), f.decimal(m.chargeable_weight_kg)],
          [t("orders.detail.metrics.suggested_load_type"), f.text(m.suggested_load_type)],
        ]}
      />
      {(m.lines_without_weight > 0 || m.lines_without_ldm > 0) && (
        <p className="order-hint">
          {[
            m.lines_without_weight > 0 && t("orders.detail.metrics.lines_without_weight", { count: m.lines_without_weight }),
            m.lines_without_ldm > 0 && t("orders.detail.metrics.lines_without_ldm", { count: m.lines_without_ldm }),
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
      )}

      {order.dangerous_goods.length > 0 && (
        <>
          <h3>{t("orders.detail.dangerousGoods")}</h3>
          <ul className="order-dg-list">
            {order.dangerous_goods.map((dg) => (
              <li key={dg.id} className="register-card">
                <Fields
                  items={[
                    [label("un_number"), f.text(dg.un_number ? `UN ${dg.un_number}` : null)],
                    [label("proper_shipping_name"), f.text(dg.proper_shipping_name)],
                    [
                      label("hazard_class"),
                      `${f.text(dg.hazard_class)}${dg.subsidiary_hazards.length ? ` (${dg.subsidiary_hazards.join(", ")})` : ""}`,
                    ],
                    [label("packing_group"), f.text(dg.packing_group)],
                    [
                      label("package_count"),
                      dg.package_count === null
                        ? f.none
                        : `${f.integer(dg.package_count)}${dg.package_type ? ` ${dg.package_type}` : ""}`,
                    ],
                    [label("quantity"), dg.quantity ? `${f.decimal(dg.quantity)} ${dg.quantity_unit ?? ""}`.trimEnd() : f.none],
                    [label("transport_category"), f.integer(dg.transport_category)],
                    [label("tunnel_code"), f.text(dg.tunnel_code)],
                    [
                      label("line_index"),
                      dg.line_index === null ? f.none : String((order.lines[dg.line_index]?.line_no ?? dg.line_index + 1)),
                    ],
                    [
                      label("requirements"),
                      [
                        dg.environmentally_hazardous && label("environmentally_hazardous"),
                        dg.limited_quantity && label("limited_quantity"),
                        dg.excepted_quantity && label("excepted_quantity"),
                      ]
                        .filter(Boolean)
                        .join(", ") || f.none,
                    ],
                  ]}
                />
              </li>
            ))}
          </ul>
        </>
      )}

      {order.temperature && (
        <>
          <h3>{t("orders.detail.temperature")}</h3>
          <Fields
            items={[
              [label("temp_setpoint_c"), f.decimal(order.temperature.temp_setpoint_c)],
              [`${label("temp_min_c")} … ${label("temp_max_c")}`, f.range(order.temperature.temp_min_c, order.temperature.temp_max_c)],
              [label("temp_tolerance_min"), f.integer(order.temperature.temp_tolerance_min)],
              [label("precool_required"), f.yesNo(order.temperature.precool_required)],
              [label("gdp"), f.yesNo(order.temperature.gdp)],
            ]}
          />
        </>
      )}
    </>
  );
}

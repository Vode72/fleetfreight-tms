import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import { useAuth } from "../../auth/useAuth";
import { hasRole } from "../../auth/roles";
import { PHONE_QUERY, useMediaQuery } from "../../layout/useMediaQuery";
import { ConfirmPanel } from "../registers/EditPanel";
import { formatDecimal, formatInteger, formatRange } from "../registers/format";
import "../registers/registers.css";
import { formatDate, formatWindow } from "./format";
import { FormContext, RequiredMark } from "./FormFields";
import { fieldLabel, findingDetail, findingLabel, packageTypeLabel } from "./labels";
import { NewPartyPanel, type NewParty } from "./NewPartyPanel";
import { OrderActions, type ActionInput, type ActionName } from "./OrderActions";
import { OrderFormSections } from "./OrderForm";
import { formSnapshot, emptyForm, fieldElementId, formFromDetail, isMegaHeight, LOAD_UNIT_REQUIREMENTS, readForm, type OrderForm } from "./orderForm";
import { OrderHistory } from "./OrderHistory";
import { OrderMarks, StatusBadge } from "./OrderMarks";
import "./orders.css";
import { pathLabel, ProblemNotice } from "./ProblemNotice";
import { problemOf, type Problem } from "./problems";
import { useLoad } from "./useLoad";
import { useRequiredFields } from "./useRequiredFields";

type OrderDetail = components["schemas"]["OrderDetail"];
type NamedRef = components["schemas"]["NamedRef"];
type PlaceRef = components["schemas"]["PlaceRef"];
type Finding = components["schemas"]["Finding"];
type OrderInput = components["schemas"]["OrderIn"];
type OrderLine = components["schemas"]["OrderLineOut"];

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** What the page tells after an action that leaves it (router state). */
export interface OrderNotice {
  notice: "created" | "copied" | "copiedDraft" | "deleted" | "confirmed" | "notConfirmed" | "confirmWarnings" | "confirmFailed";
  code?: string | null;
  /** Why the confirmation of a new order failed. */
  problem?: Problem;
}

function useCanWrite(): boolean {
  const { user } = useAuth();
  return hasRole(user, ["admin", "planner"]);
}

/**
 * Orderin avausnäkymä (D130 thin v1): the header with marks, the findings panel, the actions and the
 * sections Basics, Pickup and delivery, Goods and History on one page. The same page creates
 * (`/orders/new`) and edits (Muokkaa, or `?edit=1` after Monista) the order; admins and planners
 * write, viewers read (the API's `actions` do not know the role).
 */
export function OrderDetailPage() {
  const { t } = useTranslation();
  const { orderId = "" } = useParams();
  const canWrite = useCanWrite();
  const isNew = orderId === "new";
  const valid = UUID.test(orderId);
  // A reload after a refusal remounts the order with what the server has now.
  const [generation, setGeneration] = useState(0);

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
  const { state, retry } = useLoad(isNew ? "new" : `${orderId}#${String(generation)}`, loader);
  const navigate = useNavigate();
  const { pathname, search } = useLocation();
  const reload = useCallback(() => {
    // The notice was about the version read before.
    void navigate(`${pathname}${search}`, { replace: true, state: null });
    setGeneration((g) => g + 1);
  }, [navigate, pathname, search]);

  return (
    <div className="order-detail">
      <Link to="/orders" className="order-back">
        {t("orders.detail.back")}
      </Link>
      {isNew ? (
        canWrite ? (
          <OrderScreen key="new" initial={null} onReload={reload} />
        ) : (
          <p role="alert">{t("orders.problem.forbidden")}</p>
        )
      ) : (
        <>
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
          {state.status === "ok" && <OrderScreen key={`${orderId}#${String(generation)}`} initial={state.data} onReload={reload} />}
        </>
      )}
    </div>
  );
}

/** Warns before the page is left with unsaved changes (closing or reloading the tab). */
function useLeaveWarning(active: boolean) {
  useEffect(() => {
    if (!active) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => {
      window.removeEventListener("beforeunload", warn);
    };
  }, [active]);
}

/**
 * One order: read or edit. `initial` null = a new order. The order shown is replaced by each
 * answer the API gives, so a save or an action needs no reload.
 */
function OrderScreen({ initial, onReload }: { initial: OrderDetail | null; onReload: () => void }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const canWrite = useCanWrite();
  const [order, setOrder] = useState<OrderDetail | null>(initial);
  const startEditing = initial === null || (canWrite && initial.actions.can_edit && searchParams.get("edit") === "1");
  const [form, setForm] = useState<OrderForm | null>(() => (startEditing ? (initial ? formFromDetail(initial) : emptyForm()) : null));
  const [pristine, setPristine] = useState(() => (form ? formSnapshot(form) : ""));
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(() => (location.state as OrderNotice | null)?.problem ?? null);
  const [invalid, setInvalid] = useState<string[]>([]);
  // The findings of a refused save or confirmation; else the saved order's.
  const [refused, setRefused] = useState<Finding[] | null>(null);
  const [discarding, setDiscarding] = useState<"view" | "list" | null>(null);
  const [notice, setNotice] = useState<OrderNotice["notice"] | "saved" | "cancelled" | "moved" | null>(
    () => (location.state as OrderNotice | null)?.notice ?? null,
  );
  // The saved order's warnings are on the screen for "Vahvista" (D138).
  const [accepting, setAccepting] = useState(startEditing && notice === "confirmWarnings");
  // What stopped the confirmation is in the findings panel, which may be far from the button.
  const showFindings = notice === "notConfirmed" || notice === "confirmWarnings" || problem?.kind === "new_warnings";
  useEffect(() => {
    if (showFindings) document.getElementById("order-findings")?.focus();
  }, [showFindings]);
  const dirty = form !== null && formSnapshot(form) !== pristine;
  useLeaveWarning(dirty);

  const editing = form !== null;
  const required = useRequiredFields(form);
  // The panel is outside the order's form: a form inside a form is not valid HTML.
  const [creating, setCreating] = useState<NewParty | null>(null);
  const findings = refused ?? order?.findings ?? [];

  const fail = (status: number, body: unknown, saved: OrderDetail | null = order) => {
    const p = problemOf(status, body);
    setProblem(p);
    if (p.kind === "new_warnings" && saved) {
      // Shown in place of the old ones; the next press accepts these.
      setOrder({ ...saved, findings: p.findings });
      setAccepting(true);
    }
    setRefused(p.kind === "validation_failed" ? p.findings : null);
  };

  const run = async (request: () => Promise<boolean>) => {
    setBusy(true);
    setProblem(null);
    setNotice(null);
    try {
      return await request();
    } catch {
      setProblem({ kind: "failed" });
      return false;
    } finally {
      setBusy(false);
    }
  };

  const showSaved = (saved: OrderDetail, message: typeof notice) => {
    setOrder(saved);
    setForm(null);
    setRefused(null);
    setInvalid([]);
    setAccepting(false);
    setNotice(message);
    if (searchParams.has("edit")) setSearchParams({}, { replace: true });
  };

  const edit = () => {
    if (!order) return;
    const next = formFromDetail(order);
    setForm(next);
    setPristine(formSnapshot(next));
    setProblem(null);
    setNotice(null);
  };

  const leaveEditing = (to: "view" | "list") => {
    setDiscarding(null);
    if (to === "list" || !order) {
      void navigate("/orders");
      return;
    }
    setForm(null);
    setRefused(null);
    setInvalid([]);
    setProblem(null);
    setAccepting(false);
    if (searchParams.has("edit")) setSearchParams({}, { replace: true });
  };

  /** Sends the form as a new or a changed order. Null: not saved, and the problem is shown. */
  const send = async (input: OrderInput): Promise<OrderDetail | null> => {
    const result = order
      ? await api.PUT("/orders/{order_id}", {
          params: { path: { order_id: order.id } },
          body: { ...input, expected_updated_at: order.updated_at },
        })
      : await api.POST("/orders", { body: input });
    if (result.data) return result.data;
    fail(result.response.status, result.error);
    return null;
  };

  const readInput = (): OrderInput | null => {
    if (!form) return null;
    const reading = readForm(form);
    setInvalid(reading.invalid);
    if (!reading.input) setProblem({ kind: "invalid_input", fields: reading.invalid });
    return reading.input;
  };

  const save = async () => {
    const input = readInput();
    if (!input) return;
    await run(async () => {
      const saved = await send(input);
      if (!saved) return false;
      if (order) showSaved(saved, "saved");
      else void navigate(`/orders/${saved.id}`, { replace: true, state: { notice: "created" } satisfies OrderNotice });
      return true;
    });
  };

  /** Confirms the saved order. The server refuses a warning that is not among `shown` (D138). */
  const requestConfirm = (saved: OrderDetail, shown: readonly Finding[]) =>
    api.POST("/orders/{order_id}/confirm", {
      params: { path: { order_id: saved.id } },
      body: {
        expected_updated_at: saved.updated_at,
        shown_warnings: shown.filter((x) => x.severity === "warning").map(({ code, path, detail }) => ({ code, path, detail })),
      },
    });

  const confirm = async (saved: OrderDetail, shown: readonly Finding[]): Promise<boolean> => {
    const result = await requestConfirm(saved, shown);
    if (result.data) {
      showSaved(result.data, "confirmed");
      return true;
    }
    fail(result.response.status, result.error, saved);
    return false;
  };

  /**
   * "Tallenna ja vahvista" (D138): saves first. Blocking findings leave a draft, warnings are
   * shown before they are confirmed, and without findings the order is confirmed at once.
   */
  const saveAndConfirm = async () => {
    const input = readInput();
    if (!input) return;
    await run(async () => {
      const saved = await send(input);
      if (!saved) return false;
      const outcome = saved.findings.some((x) => x.severity === "blocking") ? "notConfirmed" : saved.findings.length > 0 ? "confirmWarnings" : null;
      if (order) {
        // The form goes on from the saved order, so a refused confirmation loses nothing.
        const next = formFromDetail(saved);
        setOrder(saved);
        setForm(next);
        setPristine(formSnapshot(next));
        setRefused(null);
        setNotice(outcome);
        setAccepting(outcome === "confirmWarnings");
        if (outcome) return false;
        let done = false;
        try {
          done = await confirm(saved, []);
        } finally {
          if (!done) setNotice("confirmFailed");
        }
        return done;
      }
      // The new order has an address now: whatever happens next, it is not created twice.
      const open = (state: OrderNotice) => void navigate(`/orders/${saved.id}${state.notice === "confirmed" ? "" : "?edit=1"}`, { replace: true, state });
      if (outcome) {
        open({ notice: outcome });
        return false;
      }
      const refusal = await requestConfirm(saved, []).then(
        (result): Problem | null => (result.data ? null : problemOf(result.response.status, result.error)),
        (): Problem => ({ kind: "failed" }),
      );
      // New warnings are among the findings the page reads: they are shown like any others.
      if (refusal?.kind === "new_warnings") open({ notice: "confirmWarnings" });
      else open(refusal ? { notice: "confirmFailed", problem: refusal } : { notice: "confirmed" });
      return refusal === null;
    });
  };

  const act = async (action: ActionName, input: ActionInput = {}): Promise<boolean> => {
    if (!order) return false;
    const path = { order_id: order.id };
    return run(async () => {
      switch (action) {
        case "confirm":
          return confirm(order, findings);
        case "cancel": {
          const result = await api.POST("/orders/{order_id}/cancel", {
            params: { path },
            body: { expected_updated_at: order.updated_at, reason: input.reason ?? "" },
          });
          if (result.data) {
            showSaved(result.data, "cancelled");
            return true;
          }
          fail(result.response.status, result.error);
          return false;
        }
        case "move": {
          const result = await api.POST("/orders/{order_id}/move-department", {
            params: { path },
            body: { expected_updated_at: order.updated_at, department_id: input.departmentId ?? "", reason: input.reason ?? null },
          });
          if (result.data) {
            showSaved(result.data, "moved");
            return true;
          }
          fail(result.response.status, result.error);
          return false;
        }
        case "delete": {
          const result = await api.DELETE("/orders/{order_id}", {
            params: { path, query: { expected_updated_at: order.updated_at } },
          });
          if (result.response.ok) {
            void navigate("/orders", { state: { notice: "deleted" } satisfies OrderNotice });
            return true;
          }
          fail(result.response.status, result.error);
          return false;
        }
      }
    });
  };

  const draft = order ? order.actions.can_confirm : true;
  const warningCount = findings.filter((x) => x.severity === "warning").length;
  // "Vahvista" covers the warnings on the screen, of the order as it was saved: a changed form is
  // saved and its warnings shown first.
  const acceptsWarnings = accepting && draft && !dirty && warningCount > 0;

  const editBar = (place: "top" | "bottom") => {
    const noteId = `order-confirm-note-${place}`;
    return (
      <div className="order-actions order-edit-bar" role="group" aria-label={t("orders.form.editActions")}>
        {acceptsWarnings && (
          <p id={noteId} className="order-confirm-note">
            {t("orders.actions.confirmWithWarnings", { count: warningCount })}
          </p>
        )}
        <div className="order-actions-buttons">
          {draft && (
            <button
              type="button"
              className="edit-primary"
              disabled={busy}
              aria-describedby={acceptsWarnings ? noteId : undefined}
              onClick={() => {
                if (acceptsWarnings) void act("confirm");
                else void saveAndConfirm();
              }}
            >
              {t(acceptsWarnings ? "orders.actions.confirm" : "orders.form.saveAndConfirm")}
            </button>
          )}
          <button type="button" className={draft ? undefined : "edit-primary"} disabled={busy} onClick={() => void save()}>
            {order ? t("orders.form.save") : t("orders.form.saveDraft")}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              const to = order ? "view" : "list";
              if (dirty) setDiscarding(to);
              else leaveEditing(to);
            }}
          >
            {t("orders.form.cancelEdit")}
          </button>
        </div>
      </div>
    );
  };

  return (
    <>
      <OrderHeader order={order} title={t("orders.form.newTitle")} />
      {/* "press Confirm" is not said while the button saves first (the form was changed) */}
      {notice && (notice !== "confirmWarnings" || acceptsWarnings) && (notice !== "confirmFailed" || draft) && (
        <p role="status" className="order-notice">
          {t(`orders.notice.${notice}`, {
            // The order code is told to the customer, so the confirmation shows it.
            code: (notice === "confirmed" ? order?.order_code : (location.state as OrderNotice | null)?.code) ?? "",
          })}
        </p>
      )}
      <FindingsPanel order={order} findings={findings} editing={editing} />
      {problem && <ProblemNotice problem={problem} onReload={order ? onReload : undefined} />}
      {editing ? (
        <FormContext.Provider value={{ editable: order?.actions.editable_fields ?? null, findings, invalid, busy, required }}>
          {editBar("top")}
          {required.size > 0 && (
            <p className="order-hint">
              <RequiredMark /> {t("orders.form.requiredLegend")}
              {(order === null || order.status === "draft") && ` ${t("orders.form.requiredDraft")}`}
            </p>
          )}
          {order?.actions.editable_fields && <p className="order-hint">{t("orders.form.limitedEditing")}</p>}
          <form
            className="order-form"
            aria-label={order ? t("orders.form.editLabel") : t("orders.form.newTitle")}
            onSubmit={(event) => {
              event.preventDefault();
              void save();
            }}
          >
            <OrderFormSections
              form={form}
              onCreate={setCreating}
              departmentLocked={order?.actions.can_move_department ?? false}
              setForm={(update) => {
                setForm((f) => (f ? update(f) : f));
              }}
            />
          </form>
          {creating && (
            <NewPartyPanel
              request={creating}
              onClose={() => {
                setCreating(null);
              }}
            />
          )}
          {order && (
            <Section id="order-saved-totals" title={t("orders.form.savedTotals")}>
              <p className="order-hint">{t("orders.form.savedTotalsHint")}</p>
              <GoodsTotals order={order} />
            </Section>
          )}
          {editBar("bottom")}
        </FormContext.Provider>
      ) : (
        order && (
          <>
            {canWrite && <OrderActions order={order} busy={busy} problem={problem} onEdit={edit} onAction={act} />}
            <ReadSections order={order} />
          </>
        )
      )}
      {order && (
        <Section id="order-history" title={t("orders.detail.sections.history")}>
          <OrderHistory order={order} />
        </Section>
      )}
      {discarding && (
        <ConfirmPanel
          title={t("orders.form.discardTitle")}
          text={t("orders.form.discardText")}
          confirmLabel={t("orders.form.discard")}
          error={null}
          busy={false}
          onClose={() => {
            setDiscarding(null);
          }}
          onConfirm={() => {
            leaveEditing(discarding);
          }}
        />
      )}
    </>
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

/** The party a paying company pays for (D142), after the company's name. */
function PaysFor({ name }: { name: string }) {
  const { t } = useTranslation();
  return <span className="muted">{` (${t("orders.detail.paysFor", { name })})`}</span>;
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

function Section({ id, title, children, focusable = false }: { id: string; title: string; children: ReactNode; focusable?: boolean }) {
  return (
    <section className="order-section" aria-labelledby={id}>
      <h2 id={id} tabIndex={focusable ? -1 : undefined}>
        {title}
      </h2>
      {children}
    </section>
  );
}

function OrderHeader({ order, title }: { order: OrderDetail | null; title?: string }) {
  const { t } = useTranslation();
  if (!order) {
    return (
      <header className="order-header">
        <h1 className="page-title">{title}</h1>
      </header>
    );
  }
  const { names } = order;
  return (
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
  );
}

/** The order's sections, read only (2C-1c-1). */
function ReadSections({ order }: { order: OrderDetail }) {
  const { t } = useTranslation();
  const f = useFormat();
  const { names } = order;
  const label = (field: string) => fieldLabel(t, field);
  const instruction = (text: string | null, visibility: OrderDetail["pickup_instruction_visibility"]) =>
    text ? `${text} (${t(`orders.visibility.${visibility}`)})` : f.none;

  return (
    <>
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
                {names.payer_party && <PaysFor name={names.payer_party.name} />}
                {names.payer && <span className="muted">{` (${t(`orders.payerSource.${order.payer_source}`)})`}</span>}
              </span>,
            ],
            [label("department_id"), <Name key="d" value={names.department} />],
            [label("shipper_customer_id"), <Name key="s" value={names.shipper} />],
            [label("consignee_customer_id"), <Name key="cn" value={names.consignee} />],
            [label("customer_reference"), f.text(order.customer_reference)],
            [label("po_number"), f.text(order.po_number)],
            [
              label("incoterm_code"),
              order.incoterm_code
                ? t("orders.detail.incoterm", {
                    term: [order.incoterm_code, order.incoterm_place].filter(Boolean).join(" "),
                    version: order.incoterm_version,
                  })
                : f.none,
            ],
            [
              label("freight_terms"),
              order.freight_terms ? (
                <span key="ft">
                  {t(`orders.freightTerms.${order.freight_terms}`)}
                  <span className="muted">{` · ${t("orders.detail.derived")}`}</span>
                </span>
              ) : (
                f.none
              ),
            ],
            [label("source"), t(`orders.source.${order.source}`)],
            [label("confirmed_at"), f.dateTime(order.confirmed_at)],
            ...(order.quote_valid_until ? [[label("quote_valid_until"), f.date(order.quote_valid_until)] as [string, ReactNode]] : []),
            ...(order.cancel_reason ? [[label("cancel_reason"), order.cancel_reason] as [string, ReactNode]] : []),
            ...(order.reject_reason ? [[label("reject_reason"), order.reject_reason] as [string, ReactNode]] : []),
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
                [label("delivery_notice_required"), f.yesNo(order.delivery_notice_required)],
              ]}
            />
          </div>
        </div>
      </Section>

      <Section id="order-goods" title={t("orders.detail.sections.goods")}>
        <GoodsSection order={order} />
      </Section>

      <Section id="order-notes" title={t("orders.detail.sections.notes")}>
        <Fields
          items={[
            [label("note_internal"), f.text(order.note_internal)],
            [label("note_carrier"), f.text(order.note_carrier)],
            [label("note_freight_exchange"), f.text(order.note_freight_exchange)],
          ]}
        />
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

function FindingList({ title, findings, linked }: { title: string; findings: readonly Finding[]; linked: boolean }) {
  const { t } = useTranslation();
  if (findings.length === 0) return null;
  return (
    <div>
      <h3>{title}</h3>
      <ul>
        {findings.map((finding, index) => (
          <li key={`${finding.code}-${finding.path ?? ""}-${String(index)}`}>
            {findingLabel(t, finding.code, finding.detail)}
            {findingDetail(t, finding.code, finding.detail) && (
              <span className="muted">{` · ${findingDetail(t, finding.code, finding.detail) ?? ""}`}</span>
            )}
            {/* The field the finding is about (D130): a link to the input while editing. */}
            {finding.path &&
              (linked ? (
                <a className="order-finding-field" href={`#${fieldElementId(finding.path)}`}>
                  {pathLabel(t, finding.path)}
                </a>
              ) : (
                <span className="order-finding-field">{pathLabel(t, finding.path)}</span>
              ))}
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * Findings panel (D130): blocking findings, warnings, active holds and the payer suggestion. The
 * findings are the server's, of the saved order or of a refused save; while editing they link to
 * the fields and say that they change only when the order is saved.
 */
function FindingsPanel({ order, findings, editing }: { order: OrderDetail | null; findings: readonly Finding[]; editing: boolean }) {
  const { t } = useTranslation();
  const blocking = findings.filter((x) => x.severity === "blocking");
  const warnings = findings.filter((x) => x.severity === "warning");
  const holds = order?.holds ?? [];
  const suggestion = order?.payer_suggestion ?? null;
  const names = order?.names;
  const suggested =
    suggestion && names
      ? [names.customer, names.payer, names.shipper, names.consignee].find((n) => n?.id === suggestion.customer_id)
      : undefined;
  // A party's paying company (D142) need not be on the order: the suggestion names it.
  const suggestedName = suggestion?.customer_name ?? "";
  // The stored payer is shown when it was chosen by hand, and when the suggestion differs from it:
  // a customer card changed later does not change the order (D142).
  const manual = order?.payer_source === "manual";
  const storedPayer = manual || (suggestion?.customer_id && suggestion.customer_id !== names?.payer?.id) ? (names?.payer ?? null) : null;
  // D140: an Incoterm suggestion says which side pays, e.g. "DAP → seller pays".
  const payerBasisLabel = (s: components["schemas"]["PayerSuggestionOut"]) =>
    s.basis === "incoterm" && s.incoterm && s.side
      ? t(`orders.detail.payerSide.${s.side}`, { code: s.incoterm })
      : t(`orders.detail.payerBasis.${s.basis ?? "orderer"}`);

  return (
    <Section id="order-findings" focusable title={t("orders.detail.sections.findings")}>
      {editing && <p className="order-hint">{t("orders.form.findingsOnSave")}</p>}
      {blocking.length === 0 && warnings.length === 0 && holds.length === 0 && (
        <p className="muted">{t("orders.detail.noFindings")}</p>
      )}
      <div className="order-findings">
        <div className="order-findings-group" data-tone="severity-red" hidden={blocking.length === 0}>
          <FindingList title={t("orders.detail.blocking")} findings={blocking} linked={editing} />
        </div>
        <div className="order-findings-group" data-tone="severity-orange" hidden={warnings.length === 0}>
          <FindingList title={t("orders.detail.warnings")} findings={warnings} linked={editing} />
        </div>
        {holds.length > 0 && (
          <div className="order-findings-group" data-tone="severity-red">
            <h3>{t("orders.detail.holds")}</h3>
            <ul>
              {holds.map((hold) => (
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
      {storedPayer ? (
        // D140: a payer chosen by hand is said so; the suggestion it overrides is shown beside it.
        <p className="order-payer-suggestion">
          <strong>{manual ? t("orders.detail.payerManual") : fieldLabel(t, "payer_customer_id")}: </strong>
          <Name value={storedPayer} />
          {names?.payer_party && <PaysFor name={names.payer_party.name} />}
          {suggestion?.customer_id && suggestion.customer_id !== storedPayer.id && (
            <span className="muted">
              {` (${t("orders.detail.payerOverridden", {
                name: suggestedName,
                basis: suggestion.basis ? payerBasisLabel(suggestion) : "",
              })})`}
            </span>
          )}
        </p>
      ) : suggestion && (
        <p className="order-payer-suggestion">
          <strong>{t("orders.detail.payerSuggestion")}: </strong>
          {suggestion.customer_id === null ? (
            t("orders.detail.noPayerSuggestion")
          ) : (
            <>
              {suggested ? <Name value={suggested} /> : suggestedName}
              {suggestion.party_name && <PaysFor name={suggestion.party_name} />}
              {suggestion.basis && <span className="muted">{` (${payerBasisLabel(suggestion)})`}</span>}
            </>
          )}
        </p>
      )}
    </Section>
  );
}

/** The order's totals as the server last computed them (D136); the form never recomputes them. */
function GoodsTotals({ order }: { order: OrderDetail }) {
  const { t } = useTranslation();
  const f = useFormat();
  const m = order.metrics;
  return (
    <>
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
    </>
  );
}

function GoodsSection({ order }: { order: OrderDetail }) {
  const { t } = useTranslation();
  const f = useFormat();
  const phone = useMediaQuery(PHONE_QUERY);
  const label = (field: string) => fieldLabel(t, field);
  // D139: the load unit's requirements together, the minimum internal height with them.
  const requirements = [
    ...LOAD_UNIT_REQUIREMENTS.filter((name) => order[name]).map(label),
    ...(order.min_internal_height_m === null
      ? []
      : [
          isMegaHeight(order.min_internal_height_m)
            ? t("orders.form.mega")
            : t("orders.detail.megaWithHeight", { height: f.decimal(order.min_internal_height_m) }),
        ]),
  ];

  const lineFields = (line: OrderLine): [string, ReactNode][] => [
    [label("description"), f.text(line.description)],
    [
      label("quantity"),
      line.quantity === null
        ? f.none
        : `${f.integer(line.quantity)}${line.package_type ? ` ${packageTypeLabel(t, line.package_type)}` : ""}${
            line.inner_quantity !== null ? ` (${f.integer(line.inner_quantity)} ${line.inner_package_type ? packageTypeLabel(t, line.inner_package_type) : ""})`.trimEnd() : ""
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
          [label("customs_required"), f.yesNo(order.customs_required)],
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
      <GoodsTotals order={order} />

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

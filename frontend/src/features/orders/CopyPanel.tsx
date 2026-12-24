import { useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import { EditPanel } from "../registers/EditPanel";
import { formatTime } from "./format";
import { FormContext, TextInput, TimeInput } from "./FormFields";
import { fieldLabel, findingLabel } from "./labels";
import type { OrderNotice } from "./OrderDetailPage";
import { EMPTY_WINDOW, withTimesRead, withWindowValue, type WindowDraft } from "./orderForm";
import { ProblemNotice } from "./ProblemNotice";
import { problemOf, type Problem } from "./problems";
import { parseClock } from "./times";

type Window = components["schemas"]["WindowOut"];
type Stop = "pickup" | "delivery";
type TimeName = "earliest_time" | "latest_time";

/** What the panel needs of the order copied; the list's rows have it too. */
export interface CopySource {
  id: string;
  order_code: string | null;
  pickup: Window;
  delivery: Window;
  delivery_time_type: components["schemas"]["TimeType"] | null;
}

const STOPS: readonly Stop[] = ["pickup", "delivery"];
const TIMES: readonly TimeName[] = ["earliest_time", "latest_time"];

/** "06:00–12:00", or the one time there is. */
function timesText({ earliest_time, latest_time }: Window): string {
  return [earliest_time, latest_time].filter((v): v is string => v !== null).map(formatTime).join("–");
}

/**
 * Monista (D138): asks the new days and the customer's reference; everything may be left out. A
 * day is both Earliest and Latest, also when the old window was longer. The old clock times come
 * along only with their button, because they were agreed for another shipment. A Termin delivery
 * needs a clock time with its day, so the field is there without the button.
 */
export function CopyPanel({ source, onClose: close }: { source: CopySource; onClose: () => void }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const id = useId();
  const [windows, setWindows] = useState<Record<Stop, WindowDraft>>({ pickup: EMPTY_WINDOW, delivery: EMPTY_WINDOW });
  const [reference, setReference] = useState("");
  const [previous, setPrevious] = useState(false);
  const [busy, setBusy] = useState(false);
  const [invalid, setInvalid] = useState<string[]>([]);
  const [problem, setProblem] = useState<Problem | null>(null);

  // Closing would not stop a running request: the copy would open anyway, or be made twice.
  const sending = useRef(false);
  const onClose = () => {
    if (!sending.current) close();
  };

  const termin = source.delivery_time_type === "TERMIN";
  const old = STOPS.map((stop) => ({ stop, text: timesText(source[stop]) })).filter(({ text }) => text !== "");

  const setWindow = (stop: Stop, change: (w: WindowDraft) => WindowDraft) => {
    setWindows((all) => ({ ...all, [stop]: change(all[stop]) }));
  };
  const fillPrevious = (use: boolean) => {
    setPrevious(use);
    for (const stop of STOPS) {
      // A time typed here stays: only empty fields are filled, and only the old times taken away.
      setWindow(stop, (w) => {
        const time = (name: TimeName) => {
          const before = source[stop][name] ? formatTime(source[stop][name]) : "";
          if (use) return w[name] === "" ? before : w[name];
          return w[name] === before ? "" : w[name];
        };
        return { ...w, earliest_time: time("earliest_time"), latest_time: time("latest_time") };
      });
    }
  };

  const copy = async () => {
    const unread: string[] = [];
    const read = (stop: Stop) => {
      const value = withTimesRead(windows[stop]);
      // A time belongs to its day: without one the time fields are not shown either.
      if (value.earliest_date === "") return {};
      const time = (name: TimeName) => {
        const text = value[name].trim();
        if (text !== "" && parseClock(text) === null) unread.push(`${stop}.${name}`);
        return text || null;
      };
      return { date: value.earliest_date, earliest_time: time("earliest_time"), latest_time: time("latest_time") };
    };
    const body = { pickup: read("pickup"), delivery: read("delivery"), customer_reference: reference.trim() || null };
    setInvalid(unread);
    if (unread.length > 0) {
      setProblem({ kind: "invalid_input", fields: unread });
      return;
    }
    sending.current = true;
    setBusy(true);
    setProblem(null);
    try {
      const result = await api.POST("/orders/{order_id}/copy", { params: { path: { order_id: source.id } }, body });
      if (result.data) {
        const code = source.order_code;
        void navigate(`/orders/${result.data.id}?edit=1`, { state: { notice: code ? "copied" : "copiedDraft", code } satisfies OrderNotice });
        return;
      }
      setProblem(problemOf(result.response.status, result.error));
    } catch {
      setProblem({ kind: "failed" });
    }
    sending.current = false;
    setBusy(false);
  };

  return (
    <EditPanel title={source.order_code ? t("orders.copy.title", { code: source.order_code }) : t("orders.copy.titleDraft")} onClose={onClose}>
      <FormContext.Provider value={{ editable: null, findings: [], invalid, busy }}>
        <form
          className="edit-form"
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            void copy();
          }}
        >
          <div className="edit-body order-copy-body">
            {problem && <CopyProblem problem={problem} />}
            <p className="order-hint">{t("orders.copy.text")}</p>
            {STOPS.map((stop) => (
              <fieldset key={stop} className="edit-zone order-window">
                <legend>{t(`orders.columns.${stop}`)}</legend>
                <TextInput
                  type="date"
                  path={`${stop}.date`}
                  label={t(`orders.copy.${stop}Date`)}
                  value={windows[stop].earliest_date}
                  onChange={(v) => {
                    setWindow(stop, (w) => withWindowValue(w, "earliest_date", v));
                  }}
                />
                {windows[stop].earliest_date !== "" && (
                  <CopyTimes
                    stop={stop}
                    // A Termin's deadline is always asked; the other times only with the button,
                    // or when a range typed as the deadline filled them.
                    names={TIMES.filter(
                      (name) => previous || windows[stop][name] !== "" || (stop === "delivery" && termin && name === "latest_time"),
                    )}
                    window={windows[stop]}
                    onChange={(change) => {
                      setWindow(stop, change);
                    }}
                  />
                )}
                {stop === "delivery" && termin && <p className="order-hint edit-wide">{t("orders.copy.termin")}</p>}
              </fieldset>
            ))}
            {old.length > 0 && (
              <div className="order-copy-times">
                <button
                  type="button"
                  disabled={busy}
                  aria-describedby={`${id}-old`}
                  onClick={() => {
                    fillPrevious(!previous);
                  }}
                >
                  {t(previous ? "orders.copy.withoutTimes" : "orders.copy.previousTimes")}
                </button>
                <p id={`${id}-old`} className="order-hint">
                  {old.map(({ stop, text }) => `${t(`orders.columns.${stop}`)} ${text}`).join(" · ")}
                  {previous && old.some(({ stop }) => source[stop].earliest_date !== source[stop].latest_date) && ` · ${t("orders.copy.severalDays")}`}
                  {previous && STOPS.some((stop) => windows[stop].earliest_date === "") && ` · ${t("orders.copy.timesNeedDay")}`}
                </p>
              </div>
            )}
            <TextInput path="customer_reference" label={fieldLabel(t, "customer_reference")} value={reference} maxLength={100} onChange={setReference} />
          </div>
          <div className="edit-actions">
            <button type="button" disabled={busy} onClick={onClose}>
              {t("registers.form.cancel")}
            </button>
            <button type="submit" className="edit-primary" disabled={busy}>
              {t("orders.copy.submit")}
            </button>
          </div>
        </form>
      </FormContext.Provider>
    </EditPanel>
  );
}

function CopyTimes({
  stop,
  names,
  window,
  onChange,
}: {
  stop: Stop;
  names: readonly TimeName[];
  window: WindowDraft;
  onChange: (change: (w: WindowDraft) => WindowDraft) => void;
}) {
  const { t } = useTranslation();
  return names.map((name) => (
    <TimeInput
      key={name}
      path={`${stop}.${name}`}
      rule={stop}
      label={fieldLabel(t, `${stop}_${name}`)}
      value={window[name]}
      onChange={(v) => {
        onChange((w) => withWindowValue(w, name, v));
      }}
      onRead={() => {
        onChange(withTimesRead);
      }}
    />
  ));
}

/** The server's findings by name: the panel has no findings panel to point to. */
function CopyProblem({ problem }: { problem: Problem }) {
  const { t } = useTranslation();
  if (problem.kind !== "validation_failed") return <ProblemNotice problem={problem} />;
  return (
    <div role="alert" className="register-error order-problem">
      <span>{t("orders.copy.refused")}</span>
      <ul>
        {problem.findings.map((finding, index) => (
          <li key={`${finding.code}-${String(index)}`}>{findingLabel(t, finding.code, finding.detail)}</li>
        ))}
      </ul>
    </div>
  );
}

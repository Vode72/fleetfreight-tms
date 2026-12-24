import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";

import en from "../../i18n/en.json";
import { fieldLabel, lineFieldLabel } from "./labels";
import { fieldOfPath } from "./orderForm";
import type { Problem } from "./problems";

type BlockKey = keyof typeof en.orders.problem.block;
type ReferenceKey = keyof typeof en.orders.problem.reference;
type StatusKey = keyof typeof en.orders.status;

const has = <K extends string>(table: Record<K, string>, key: string): key is K => Object.hasOwn(table, key);

/** `lines[0].weight_kg` → "No. 1: Gross weight, line total (kg)"; `lines.weight_kg` → "No.: Gross weight, line total (kg)"; `lines` → "Lines". */
export function pathLabel(t: TFunction, finding: string): string {
  const path = fieldOfPath(finding);
  const row = /^(lines|dangerous_goods)(?:\[(\d+)\])?\.?(.*)$/.exec(path);
  if (row) {
    const [, group = "", index, rest = ""] = row;
    // The rows as a whole (adding or removing them): "Lines", "Dangerous goods (ADR)".
    if (index === undefined && rest === "") return t(group === "lines" ? "orders.detail.lines" : "orders.detail.dangerousGoods");
    const groupLabel = group === "lines" ? fieldLabel(t, "line_no") : t("orders.form.dangerousGoodShort");
    const head = index === undefined ? groupLabel : `${groupLabel} ${String(Number(index) + 1)}`;
    return rest ? `${head}: ${group === "lines" ? lineFieldLabel(t, rest) : fieldLabel(t, rest)}` : head;
  }
  // A stop's own findings are about its place or its window (D80, D120).
  if (path === "pickup" || path === "delivery") return t(`orders.columns.${path}`);
  const [head = path, tail] = path.split(".");
  if (head === "temperature") return tail ? `${t("orders.detail.temperature")}: ${fieldLabel(t, tail)}` : t("orders.detail.temperature");
  if ((head === "pickup" || head === "delivery") && tail) return fieldLabel(t, `${head}_${tail}`);
  return fieldLabel(t, head);
}

const status = (t: TFunction, value: string) => (has<StatusKey>(en.orders.status, value) ? t(`orders.status.${value}`) : value);

/** The plain-language text of a refused request (D138: 409 and 422). */
export function problemText(t: TFunction, problem: Problem): string {
  const fields = (paths: string[]) => paths.map((p) => pathLabel(t, p)).join(", ");
  switch (problem.kind) {
    case "stale":
      return t("orders.problem.stale");
    case "not_editable":
      return t("orders.problem.notEditable", {
        fields: fields(problem.fields),
        allowed: problem.allowed.length ? fields(problem.allowed) : t("orders.none"),
      });
    case "not_deletable":
      return t("orders.problem.notDeletable");
    case "deletion_blocked":
      return t("orders.problem.deletionBlocked", {
        blocks: problem.blocks.map((b) => (has<BlockKey>(en.orders.problem.block, b) ? t(`orders.problem.block.${b}`) : b)).join(", "),
      });
    case "forbidden_transition":
      return t("orders.problem.forbiddenTransition", { current: status(t, problem.current), target: status(t, problem.target) });
    case "new_warnings":
      return t("orders.problem.newWarnings");
    case "reason_required":
      return t("orders.problem.reasonRequired");
    case "department_unchanged":
      return t("orders.problem.departmentUnchanged");
    case "validation_failed":
      return t("orders.problem.validationFailed", { count: problem.findings.length });
    case "reference":
      return has<ReferenceKey>(en.orders.problem.reference, problem.code)
        ? t(`orders.problem.reference.${problem.code}`, { field: pathLabel(t, problem.field) })
        : t("orders.problem.failed");
    case "invalid_input":
      return t("orders.problem.invalidInput", { fields: fields(problem.fields) });
    case "forbidden":
      return t("orders.problem.forbidden");
    case "not_found":
      return t("orders.problem.notFound");
    case "failed":
      return t("orders.problem.failed");
  }
}

/** The refusal as an alert; a stale or moved-on order offers a reload (it drops unsaved edits). */
export function ProblemNotice({ problem, onReload }: { problem: Problem; onReload?: () => void }) {
  const { t } = useTranslation();
  const reload = onReload && (problem.kind === "stale" || problem.kind === "forbidden_transition" || problem.kind === "not_editable");
  return (
    <div role="alert" className="register-error order-problem">
      <span>{problemText(t, problem)}</span>
      {reload && (
        <button type="button" onClick={onReload}>
          {t("orders.problem.reload")}
        </button>
      )}
    </div>
  );
}

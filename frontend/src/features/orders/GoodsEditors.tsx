import { useContext, useState } from "react";
import { useTranslation } from "react-i18next";

import { CheckInput, FindingMessages, FormContext, RequiredMark, SelectInput, TextInput } from "./FormFields";
import { fieldLabel, lineFieldLabel, packageTypeLabel } from "./labels";
import {
  emptyDangerousGood,
  emptyLine,
  emptyTemperature,
  fieldElementId,
  findingsAt,
  findingsUnder,
  isEditable,
  PACKAGE_TYPES,
  PALLET_TYPES,
  type DangerousGoodDraft,
  type LineDraft,
  type OrderForm,
  type TemperatureDraft,
} from "./orderForm";

type SetForm = (update: (form: OrderForm) => OrderForm) => void;

/** Findings of a row itself or of its fields, so nothing the server said is lost from view. */
function RowFindings({ prefix }: { prefix: string }) {
  const { findings } = useContext(FormContext);
  const rowOnly = findingsUnder(findings, prefix).filter((f) => f.path === prefix);
  return <FindingMessages findings={rowOnly} />;
}

/**
 * A line's fields in the order they are keyed in from a transport order: count and packaging,
 * description, gross weight, package dimensions, the line's declared totals, inner packages,
 * marks and numbers, odour (D136: weight is the line's gross total, dimensions per package).
 */
type LineFieldSpec =
  | { kind: "text"; name: "description" | "marks"; max: number; wide?: boolean }
  | { kind: "package"; name: "package_type" | "inner_package_type" }
  | { kind: "integer" | "decimal"; name: "quantity" | "inner_quantity" | "length_cm" | "width_cm" | "height_cm" | "declared_pallet_places" | "weight_kg" | "volume_m3" | "declared_ldm" }
  | { kind: "pallet" }
  | { kind: "flag"; name: "stackable" | "odour_emitting" | "odour_sensitive" };

const LINE_FIELDS: LineFieldSpec[] = [
  { kind: "integer", name: "quantity" },
  { kind: "pallet" },
  { kind: "package", name: "package_type" },
  { kind: "flag", name: "stackable" },
  { kind: "text", name: "description", max: 2000, wide: true },
  { kind: "decimal", name: "weight_kg" },
  { kind: "integer", name: "length_cm" },
  { kind: "integer", name: "width_cm" },
  { kind: "integer", name: "height_cm" },
  { kind: "decimal", name: "declared_ldm" },
  { kind: "decimal", name: "volume_m3" },
  { kind: "integer", name: "declared_pallet_places" },
  { kind: "integer", name: "inner_quantity" },
  { kind: "package", name: "inner_package_type" },
  { kind: "text", name: "marks", max: 2000, wide: true },
  { kind: "flag", name: "odour_emitting" },
  { kind: "flag", name: "odour_sensitive" },
];

/**
 * Kollilaji (D149): chosen from the list. A text from before the list stays a choice of its own
 * line, so saving the line again does not change it.
 */
function PackageTypeInput({ path, rule, label, value, onChange }: { path: string; rule: string; label: string; value: string; onChange: (value: string) => void }) {
  const { t } = useTranslation();
  const [old] = useState(() => (value !== "" && !PACKAGE_TYPES.some((p) => p === value) ? value : null));
  return (
    <SelectInput
      path={path}
      rule={rule}
      label={label}
      value={value}
      emptyLabel={t("orders.none")}
      options={[
        ...(old === null ? [] : [{ value: old, label: t("orders.form.oldPackageType", { value: old }) }]),
        ...PACKAGE_TYPES.map((v) => ({ value: v, label: packageTypeLabel(t, v) })),
      ]}
      onChange={onChange}
    />
  );
}

/**
 * Rivieditori (D130): one card per line with every line field. Adding and removing lines follows
 * the editing rule `lines`, each field `lines.<name>` (D138: a delivered order corrects only the
 * weight and the declared LDM of the existing lines; its quantity is locked).
 */
export function LineEditor({ form, setForm }: { form: OrderForm; setForm: SetForm }) {
  const { t } = useTranslation();
  const ctx = useContext(FormContext);
  const structural = !ctx.busy && isEditable(ctx.editable, "lines");
  const label = (name: string) => lineFieldLabel(t, name);

  const setLine = (index: number, patch: Partial<LineDraft>) => {
    setForm((f) => ({ ...f, lines: f.lines.map((line, i) => (i === index ? { ...line, ...patch } : line)) }));
  };
  const remove = (index: number) => {
    setForm((f) => ({
      ...f,
      lines: f.lines.filter((_, i) => i !== index),
      // An ADR line on the removed line moves to the order; later lines shift by one.
      dangerous_goods: f.dangerous_goods.map((dg) => {
        if (dg.line_index === "") return dg;
        const at = Number(dg.line_index);
        if (at === index) return { ...dg, line_index: "" };
        return at > index ? { ...dg, line_index: String(at - 1) } : dg;
      }),
    }));
  };

  return (
    <div className="order-editor" id={fieldElementId("lines")}>
      <h3>
        {t("orders.detail.lines")}
        {ctx.required?.has("lines") && <RequiredMark />}
      </h3>
      <FindingMessages findings={findingsAt(ctx.findings, "lines")} />
      {form.lines.length === 0 && <p className="muted">{t("orders.detail.noLines")}</p>}
      <ol className="order-editor-rows">
        {form.lines.map((line, index) => {
          const base = `lines[${String(index)}]`;
          const title = `${label("line_no")} ${String(index + 1)}`;
          return (
            <li key={line.key}>
              <fieldset className="order-editor-row">
                <legend>{title}</legend>
                <RowFindings prefix={base} />
                {/* One of several fields is enough, so they are not marked one by one (D143). */}
                {ctx.required?.has(`${base}.size`) && (
                  <p className="order-hint">
                    <RequiredMark /> {t("orders.form.sizeRequired")}
                  </p>
                )}
                <div className="order-editor-grid">
                  {LINE_FIELDS.map((spec) => {
                    if (spec.kind === "pallet") {
                      return (
                        <SelectInput
                          key="pallet_type"
                          path={`${base}.pallet_type`}
                          rule="lines.pallet_type"
                          label={label("pallet_type")}
                          value={line.pallet_type}
                          emptyLabel={t("orders.none")}
                          hint={t("orders.form.palletHint")}
                          options={PALLET_TYPES.map((v) => ({ value: v, label: t(`orders.palletType.${v}`) }))}
                          onChange={(v) => {
                            setLine(index, { pallet_type: v });
                          }}
                        />
                      );
                    }
                    if (spec.kind === "package") {
                      return (
                        <PackageTypeInput
                          key={spec.name}
                          path={`${base}.${spec.name}`}
                          rule={`lines.${spec.name}`}
                          label={label(spec.name)}
                          value={line[spec.name]}
                          onChange={(v) => {
                            setLine(index, { [spec.name]: v });
                          }}
                        />
                      );
                    }
                    if (spec.kind === "flag") {
                      return (
                        <CheckInput
                          key={spec.name}
                          path={`${base}.${spec.name}`}
                          rule={`lines.${spec.name}`}
                          label={label(spec.name)}
                          checked={line[spec.name]}
                          onChange={(v) => {
                            setLine(index, { [spec.name]: v });
                          }}
                        />
                      );
                    }
                    return (
                      <TextInput
                        key={spec.name}
                        path={`${base}.${spec.name}`}
                        rule={`lines.${spec.name}`}
                        label={label(spec.name)}
                        value={line[spec.name]}
                        maxLength={spec.kind === "text" ? spec.max : undefined}
                        wide={spec.kind === "text" && spec.wide}
                        inputMode={spec.kind === "integer" ? "numeric" : spec.kind === "decimal" ? "decimal" : undefined}
                        onChange={(v) => {
                          setLine(index, { [spec.name]: v });
                        }}
                      />
                    );
                  })}
                </div>
                {structural && (
                  <button
                    type="button"
                    className="order-editor-remove"
                    onClick={() => {
                      remove(index);
                    }}
                  >
                    {t("orders.form.removeLine", { line: index + 1 })}
                  </button>
                )}
              </fieldset>
            </li>
          );
        })}
      </ol>
      {structural && (
        <button
          type="button"
          onClick={() => {
            setForm((f) => ({ ...f, lines: [...f.lines, emptyLine()] }));
          }}
        >
          {t("orders.form.addLine")}
        </button>
      )}
    </div>
  );
}

const DG_TEXT = ["un_number", "proper_shipping_name", "hazard_class", "subsidiary_hazards", "packing_group", "package_type", "quantity_unit", "tunnel_code"] as const;
const DG_MAX: Record<(typeof DG_TEXT)[number], number> = {
  un_number: 4,
  proper_shipping_name: 300,
  hazard_class: 3,
  subsidiary_hazards: 30,
  packing_group: 3,
  package_type: 50,
  quantity_unit: 2,
  tunnel_code: 20,
};
const DG_FLAGS = ["environmentally_hazardous", "limited_quantity", "excepted_quantity"] as const;

/** ADR-rivieditori: each ADR line points to a goods line (`line_index`) or to the whole order. */
export function DangerousGoodsEditor({ form, setForm }: { form: OrderForm; setForm: SetForm }) {
  const { t } = useTranslation();
  const ctx = useContext(FormContext);
  const structural = !ctx.busy && isEditable(ctx.editable, "dangerous_goods");
  const label = (name: string) => fieldLabel(t, name);
  const setRow = (index: number, patch: Partial<DangerousGoodDraft>) => {
    setForm((f) => ({ ...f, dangerous_goods: f.dangerous_goods.map((dg, i) => (i === index ? { ...dg, ...patch } : dg)) }));
  };
  const lineOptions = form.lines.map((line, i) => ({
    value: String(i),
    label: `${label("line_no")} ${String(i + 1)}${line.description ? ` · ${line.description}` : ""}`,
  }));

  return (
    <div className="order-editor" id={fieldElementId("dangerous_goods")}>
      <h3>{t("orders.detail.dangerousGoods")}</h3>
      {form.dangerous_goods.length === 0 && <p className="muted">{t("orders.form.noDangerousGoods")}</p>}
      <ol className="order-editor-rows">
        {form.dangerous_goods.map((dg, index) => {
          const base = `dangerous_goods[${String(index)}]`;
          return (
            <li key={dg.key}>
              <fieldset className="order-editor-row">
                <legend>{t("orders.form.dangerousGoodTitle", { n: index + 1 })}</legend>
                <RowFindings prefix={base} />
                <div className="order-editor-grid">
                  <SelectInput
                    path={`${base}.line_index`}
                    rule="dangerous_goods"
                    label={label("line_index")}
                    value={dg.line_index}
                    emptyLabel={t("orders.form.wholeOrder")}
                    options={lineOptions}
                    onChange={(v) => {
                      setRow(index, { line_index: v });
                    }}
                  />
                  {DG_TEXT.map((name) => (
                    <TextInput
                      key={name}
                      path={`${base}.${name}`}
                      rule="dangerous_goods"
                      label={name === "package_type" ? t("orders.form.dgPackageType") : label(name)}
                      value={dg[name]}
                      maxLength={DG_MAX[name]}
                      wide={name === "proper_shipping_name"}
                      hint={name === "subsidiary_hazards" ? t("orders.form.subsidiaryHint") : undefined}
                      onChange={(v) => {
                        setRow(index, { [name]: v });
                      }}
                    />
                  ))}
                  <TextInput
                    path={`${base}.package_count`}
                    rule="dangerous_goods"
                    label={label("package_count")}
                    value={dg.package_count}
                    inputMode="numeric"
                    onChange={(v) => {
                      setRow(index, { package_count: v });
                    }}
                  />
                  <TextInput
                    path={`${base}.quantity`}
                    rule="dangerous_goods"
                    label={label("quantity")}
                    value={dg.quantity}
                    inputMode="decimal"
                    onChange={(v) => {
                      setRow(index, { quantity: v });
                    }}
                  />
                  <TextInput
                    path={`${base}.transport_category`}
                    rule="dangerous_goods"
                    label={label("transport_category")}
                    value={dg.transport_category}
                    inputMode="numeric"
                    onChange={(v) => {
                      setRow(index, { transport_category: v });
                    }}
                  />
                  {DG_FLAGS.map((name) => (
                    <CheckInput
                      key={name}
                      path={`${base}.${name}`}
                      rule="dangerous_goods"
                      label={label(name)}
                      checked={dg[name]}
                      onChange={(v) => {
                        setRow(index, { [name]: v });
                      }}
                    />
                  ))}
                </div>
                {structural && (
                  <button
                    type="button"
                    className="order-editor-remove"
                    onClick={() => {
                      setForm((f) => ({ ...f, dangerous_goods: f.dangerous_goods.filter((_, i) => i !== index) }));
                    }}
                  >
                    {t("orders.form.removeDangerousGood", { n: index + 1 })}
                  </button>
                )}
              </fieldset>
            </li>
          );
        })}
      </ol>
      {structural && (
        <button
          type="button"
          onClick={() => {
            setForm((f) => ({ ...f, dangerous_goods: [...f.dangerous_goods, emptyDangerousGood()] }));
          }}
        >
          {t("orders.form.addDangerousGood")}
        </button>
      )}
    </div>
  );
}

const TEMP_DECIMALS = ["temp_setpoint_c", "temp_min_c", "temp_max_c"] as const;

/** Lämpötilaeditori: the requirement is on or off; its values follow the rule `temperature`. */
export function TemperatureEditor({ form, setForm }: { form: OrderForm; setForm: SetForm }) {
  const { t } = useTranslation();
  const ctx = useContext(FormContext);
  const editable = !ctx.busy && isEditable(ctx.editable, "temperature");
  const label = (name: string) => fieldLabel(t, name);
  const temp = form.temperature;
  const set = (patch: Partial<TemperatureDraft>) => {
    setForm((f) => ({ ...f, temperature: f.temperature ? { ...f.temperature, ...patch } : f.temperature }));
  };

  return (
    <div className="order-editor" id={fieldElementId("temperature")}>
      <h3>{t("orders.detail.temperature")}</h3>
      <label className="edit-check">
        <input
          type="checkbox"
          checked={temp !== null}
          disabled={!editable}
          onChange={(event) => {
            const on = event.target.checked;
            setForm((f) => ({ ...f, temperature: on ? emptyTemperature() : null }));
          }}
        />
        {t("orders.form.temperatureRequired")}
      </label>
      <FindingMessages findings={findingsAt(ctx.findings, "temperature")} />
      {temp && (
        <div className="order-editor-grid">
          {TEMP_DECIMALS.map((name) => (
            <TextInput
              key={name}
              path={`temperature.${name}`}
              rule="temperature"
              label={label(name)}
              value={temp[name]}
              inputMode="decimal"
              onChange={(v) => {
                set({ [name]: v });
              }}
            />
          ))}
          <TextInput
            path="temperature.temp_tolerance_min"
            rule="temperature"
            label={label("temp_tolerance_min")}
            value={temp.temp_tolerance_min}
            inputMode="numeric"
            onChange={(v) => {
              set({ temp_tolerance_min: v });
            }}
          />
          <CheckInput
            path="temperature.precool_required"
            rule="temperature"
            label={label("precool_required")}
            checked={temp.precool_required}
            onChange={(v) => {
              set({ precool_required: v });
            }}
          />
          <CheckInput
            path="temperature.gdp"
            rule="temperature"
            label={label("gdp")}
            checked={temp.gdp}
            onChange={(v) => {
              set({ gdp: v });
            }}
          />
        </div>
      )}
    </div>
  );
}

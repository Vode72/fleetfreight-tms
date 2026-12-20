import { useContext } from "react";
import { useTranslation } from "react-i18next";

import { CheckInput, FindingMessages, FormContext, SelectInput, TextInput } from "./FormFields";
import { fieldLabel } from "./labels";
import {
  emptyDangerousGood,
  emptyLine,
  emptyTemperature,
  fieldElementId,
  findingsAt,
  findingsUnder,
  isEditable,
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

const LINE_TEXT = ["description", "package_type", "inner_package_type", "marks"] as const;
const LINE_INTEGERS = ["quantity", "inner_quantity", "length_cm", "width_cm", "height_cm", "declared_pallet_places"] as const;
const LINE_DECIMALS = ["weight_kg", "volume_m3", "declared_ldm"] as const;
const LINE_FLAGS = ["stackable", "odour_emitting", "odour_sensitive"] as const;

/**
 * Rivieditori (D130): one card per line with every line field. Adding and removing lines follows
 * the editing rule `lines`, each field `lines.<name>` (D138: a delivered order corrects only the
 * weight and the declared LDM of the existing lines; its quantity is locked).
 */
export function LineEditor({ form, setForm }: { form: OrderForm; setForm: SetForm }) {
  const { t } = useTranslation();
  const ctx = useContext(FormContext);
  const structural = !ctx.busy && isEditable(ctx.editable, "lines");
  const label = (name: string) => fieldLabel(t, name);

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
      <h3>{t("orders.detail.lines")}</h3>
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
                <div className="order-editor-grid">
                  {LINE_TEXT.map((name) => (
                    <TextInput
                      key={name}
                      path={`${base}.${name}`}
                      rule={`lines.${name}`}
                      label={label(name)}
                      value={line[name]}
                      maxLength={name === "description" || name === "marks" ? 2000 : 30}
                      wide={name === "description"}
                      onChange={(v) => {
                        setLine(index, { [name]: v });
                      }}
                    />
                  ))}
                  {LINE_INTEGERS.map((name) => (
                    <TextInput
                      key={name}
                      path={`${base}.${name}`}
                      rule={`lines.${name}`}
                      label={label(name)}
                      value={line[name]}
                      inputMode="numeric"
                      onChange={(v) => {
                        setLine(index, { [name]: v });
                      }}
                    />
                  ))}
                  {LINE_DECIMALS.map((name) => (
                    <TextInput
                      key={name}
                      path={`${base}.${name}`}
                      rule={`lines.${name}`}
                      label={label(name)}
                      value={line[name]}
                      inputMode="decimal"
                      onChange={(v) => {
                        setLine(index, { [name]: v });
                      }}
                    />
                  ))}
                  <SelectInput
                    path={`${base}.pallet_type`}
                    rule="lines.pallet_type"
                    label={label("pallet_type")}
                    value={line.pallet_type}
                    emptyLabel={t("orders.none")}
                    options={PALLET_TYPES.map((v) => ({ value: v, label: t(`orders.palletType.${v}`) }))}
                    onChange={(v) => {
                      setLine(index, { pallet_type: v });
                    }}
                  />
                  {LINE_FLAGS.map((name) => (
                    <CheckInput
                      key={name}
                      path={`${base}.${name}`}
                      rule={`lines.${name}`}
                      label={label(name)}
                      checked={line[name]}
                      onChange={(v) => {
                        setLine(index, { [name]: v });
                      }}
                    />
                  ))}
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
                      label={label(name)}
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

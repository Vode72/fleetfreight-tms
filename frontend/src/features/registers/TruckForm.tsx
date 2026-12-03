import { useEffect, useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import {
  decimalText,
  integerText,
  isDecimal,
  normalizeDecimal,
  parseInteger,
  saveFailure,
  type ErrorKey,
  type FieldErrors,
} from "./editing";
import { CheckField, EditPanel, FormFooter, SelectField, TextField } from "./EditPanel";

type TruckType = components["schemas"]["TruckType"];
type TruckDetail = components["schemas"]["TruckDetail"];
type TruckFields = components["schemas"]["TruckFields"];
type RegisterOptions = components["schemas"]["RegisterOptions"];

const TRUCK_TYPES: readonly TruckType[] = ["tractor", "rigid_truck"];

interface Values {
  registration: string;
  type: TruckType;
  carrier_id: string;
  length_m: string;
  kerb_weight_kg: string;
  max_gross_weight_kg: string;
  axles: string;
  fifth_wheel_from_front_m: string;
  low_fifth_wheel: boolean;
  drawbar_hitch: boolean;
  max_combination_weight_kg: string;
  home_location_id: string;
}

const EMPTY: Values = {
  registration: "",
  type: "tractor",
  carrier_id: "",
  length_m: "",
  kerb_weight_kg: "",
  max_gross_weight_kg: "",
  axles: "",
  fifth_wheel_from_front_m: "",
  low_fifth_wheel: false,
  drawbar_hitch: false,
  max_combination_weight_kg: "",
  home_location_id: "",
};

function fromDetail(truck: TruckDetail): Values {
  return {
    registration: truck.registration,
    type: truck.type,
    carrier_id: truck.carrier_id,
    length_m: decimalText(truck.length_m),
    kerb_weight_kg: integerText(truck.kerb_weight_kg),
    max_gross_weight_kg: integerText(truck.max_gross_weight_kg),
    axles: integerText(truck.axles),
    fifth_wheel_from_front_m: decimalText(truck.fifth_wheel_from_front_m),
    low_fifth_wheel: truck.low_fifth_wheel,
    drawbar_hitch: truck.drawbar_hitch,
    max_combination_weight_kg: integerText(truck.max_combination_weight_kg),
    home_location_id: truck.home_location_id ?? "",
  };
}

/** Client-side check of the same rules the API applies, so errors appear in the user's language. */
export function validateTruck(values: Values): { errors: FieldErrors; body: TruckFields | null } {
  const errors: FieldErrors = {};
  const required = "registers.errors.required";
  if (!values.registration.trim()) errors.registration = required;
  if (!values.carrier_id) errors.carrier_id = required;

  const length = normalizeDecimal(values.length_m);
  if (length === null) errors.length_m = required;
  else if (!isDecimal(length, 2) || Number(length) <= 0) errors.length_m = "registers.errors.positiveDecimal";

  const integer = (field: keyof Values, optional = false): number | null => {
    const text = String(values[field]).trim();
    if (text === "") {
      if (!optional) errors[field] = required;
      return null;
    }
    const value = parseInteger(text);
    if (value === null || value <= 0) errors[field] = "registers.errors.positiveInteger";
    return value;
  };
  const kerb = integer("kerb_weight_kg");
  const gross = integer("max_gross_weight_kg");
  const axles = integer("axles");
  const combination = integer("max_combination_weight_kg", true);
  if (kerb !== null && gross !== null && gross < kerb) errors.max_gross_weight_kg = "registers.errors.grossBelowKerb";
  if (combination !== null && gross !== null && combination < gross) {
    errors.max_combination_weight_kg = "registers.errors.combinationBelowGross";
  }

  const tractor = values.type === "tractor";
  const fifthWheel = tractor ? normalizeDecimal(values.fifth_wheel_from_front_m) : null;
  if (fifthWheel !== null) {
    if (!isDecimal(fifthWheel, 2) || Number(fifthWheel) <= 0) {
      errors.fifth_wheel_from_front_m = "registers.errors.positiveDecimal";
    } else if (length !== null && isDecimal(length, 2) && Number(fifthWheel) > Number(length)) {
      errors.fifth_wheel_from_front_m = "registers.errors.fifthWheelBeyondLength";
    }
  }

  if (Object.keys(errors).length > 0 || length === null || kerb === null || gross === null || axles === null) {
    return { errors, body: null };
  }
  return {
    errors,
    body: {
      registration: values.registration,
      type: values.type,
      carrier_id: values.carrier_id,
      length_m: length,
      kerb_weight_kg: kerb,
      max_gross_weight_kg: gross,
      axles,
      // Features that do not belong to the chosen type are cleared (the API refuses them).
      fifth_wheel_from_front_m: fifthWheel,
      low_fifth_wheel: tractor && values.low_fifth_wheel,
      drawbar_hitch: !tractor && values.drawbar_hitch,
      max_combination_weight_kg: combination,
      home_location_id: values.home_location_id || null,
    },
  };
}

/** Add (truckId null) or edit a truck. */
export function TruckForm({
  truckId,
  onSaved,
  onClose,
}: {
  truckId: string | null;
  onSaved: () => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [values, setValues] = useState<Values>(EMPTY);
  const [options, setOptions] = useState<RegisterOptions | null>(null);
  const [current, setCurrent] = useState<TruckDetail | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<ErrorKey | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      const [opts, detail] = await Promise.all([
        api.GET("/register-options"),
        truckId ? api.GET("/trucks/{truck_id}", { params: { path: { truck_id: truckId } } }) : null,
      ]);
      if (cancelled) return;
      if (!opts.data || (detail && !detail.data)) {
        setLoadFailed(true);
        return;
      }
      setOptions(opts.data);
      if (detail?.data) {
        setCurrent(detail.data);
        setValues(fromDetail(detail.data));
      }
    };
    load().catch(() => {
      if (!cancelled) setLoadFailed(true);
    });
    return () => {
      cancelled = true;
    };
  }, [truckId]);

  const set = <K extends keyof Values>(field: K, value: Values[K]) => {
    setValues((old) => ({ ...old, [field]: value }));
  };

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const { errors: found, body } = validateTruck(values);
    setErrors(found);
    if (!body) {
      setFormError("registers.errors.checkFields");
      return;
    }
    setBusy(true);
    setFormError(null);
    try {
      const result = truckId
        ? await api.PATCH("/trucks/{truck_id}", { params: { path: { truck_id: truckId } }, body })
        : await api.POST("/trucks", { body });
      if (result.data) {
        onSaved();
        return;
      }
      const failure = saveFailure(result.response.status, result.error);
      setErrors(failure.fields);
      setFormError(failure.message);
    } catch {
      setFormError("registers.errors.saveFailed");
    } finally {
      setBusy(false);
    }
  };

  // Keep a current (possibly archived) choice visible while editing; new choices are active only.
  const carrierOptions = (options?.carriers ?? []).map((c) => ({ value: c.id, label: c.name }));
  if (current && !carrierOptions.some((o) => o.value === current.carrier_id)) {
    carrierOptions.push({ value: current.carrier_id, label: current.carrier_name });
  }
  const homeOptions = (options?.home_locations ?? []).map((h) => ({ value: h.id, label: h.name }));
  if (current?.home_location_id && !homeOptions.some((o) => o.value === current.home_location_id)) {
    homeOptions.push({ value: current.home_location_id, label: current.home_location_name ?? "" });
  }
  const tractor = values.type === "tractor";

  return (
    <EditPanel title={truckId ? t("registers.form.editTruck") : t("registers.form.addTruck")} onClose={onClose}>
      {loadFailed ? (
        <p role="alert" className="register-error edit-body">
          {t("registers.errors.loadFailed")}
        </p>
      ) : !options ? (
        <p role="status" className="muted edit-body">
          {t("registers.loading")}
        </p>
      ) : (
        <form className="edit-form" noValidate onSubmit={(event) => void submit(event)}>
          <div className="edit-body edit-grid">
            <TextField
              label={t("registers.columns.registration")}
              required
              maxLength={30}
              value={values.registration}
              error={errors.registration}
              onChange={(v) => {
                set("registration", v);
              }}
            />
            <SelectField
              label={t("registers.columns.type")}
              required
              value={values.type}
              error={errors.type}
              options={TRUCK_TYPES.map((v) => ({ value: v, label: t(`registers.truckType.${v}`) }))}
              hint={current?.fixed_body_registration ? t("registers.form.hasFixedBody", { registration: current.fixed_body_registration }) : undefined}
              onChange={(v) => {
                set("type", v === "rigid_truck" ? "rigid_truck" : "tractor");
              }}
            />
            <SelectField
              label={t("registers.columns.carrier")}
              required
              value={values.carrier_id}
              options={carrierOptions}
              emptyLabel={t("registers.form.choose")}
              error={errors.carrier_id}
              onChange={(v) => {
                set("carrier_id", v);
              }}
            />
            <SelectField
              label={t("registers.columns.home")}
              value={values.home_location_id}
              error={errors.home_location_id}
              options={homeOptions}
              emptyLabel={t("registers.form.noHome")}
              onChange={(v) => {
                set("home_location_id", v);
              }}
            />
            <TextField
              label={t("registers.columns.length")}
              required
              inputMode="decimal"
              value={values.length_m}
              error={errors.length_m}
              onChange={(v) => {
                set("length_m", v);
              }}
            />
            <TextField
              label={t("registers.form.kerbWeight")}
              required
              inputMode="numeric"
              value={values.kerb_weight_kg}
              error={errors.kerb_weight_kg}
              onChange={(v) => {
                set("kerb_weight_kg", v);
              }}
            />
            <TextField
              label={t("registers.columns.maxGross")}
              required
              inputMode="numeric"
              value={values.max_gross_weight_kg}
              error={errors.max_gross_weight_kg}
              onChange={(v) => {
                set("max_gross_weight_kg", v);
              }}
            />
            <TextField
              label={t("registers.columns.maxCombination")}
              inputMode="numeric"
              value={values.max_combination_weight_kg}
              error={errors.max_combination_weight_kg}
              onChange={(v) => {
                set("max_combination_weight_kg", v);
              }}
            />
            <TextField
              label={t("registers.columns.axles")}
              required
              inputMode="numeric"
              value={values.axles}
              error={errors.axles}
              onChange={(v) => {
                set("axles", v);
              }}
            />
            {tractor && (
              <TextField
                label={t("registers.form.fifthWheelFromFront")}
                inputMode="decimal"
                value={values.fifth_wheel_from_front_m}
                error={errors.fifth_wheel_from_front_m}
                onChange={(v) => {
                  set("fifth_wheel_from_front_m", v);
                }}
              />
            )}
            {tractor ? (
              <CheckField
                label={t("registers.features.lowFifthWheel")}
                checked={values.low_fifth_wheel}
                onChange={(v) => {
                  set("low_fifth_wheel", v);
                }}
              />
            ) : (
              <CheckField
                label={t("registers.features.drawbarHitch")}
                checked={values.drawbar_hitch}
                onChange={(v) => {
                  set("drawbar_hitch", v);
                }}
              />
            )}
          </div>
          <FormFooter error={formError} busy={busy} onCancel={onClose} />
        </form>
      )}
    </EditPanel>
  );
}

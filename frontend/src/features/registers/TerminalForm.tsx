import { useEffect, useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import { ContactsSection } from "../contacts/ContactsSection";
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

type TerminalDetail = components["schemas"]["TerminalDetail"];
type TerminalFields = components["schemas"]["TerminalFields"];

interface Values {
  name: string;
  address: string;
  postal_code: string;
  city: string;
  country: string;
  timezone: string;
  latitude: string;
  longitude: string;
  loading_docks: string;
  cold_storage: boolean;
  temperature_min: string;
  temperature_max: string;
  reefer_plug_count: string;
  booking_required: boolean;
  max_vehicle_length_m: string;
  side_loading_possible: boolean;
  /** D106: "" = not known, which Plan Check treats as OPEN. */
  forklift_available: TriState;
  mobile_ramp_available: TriState;
}

type TriState = "" | "yes" | "no";

function triState(value: boolean | null | undefined): TriState {
  return value === true ? "yes" : value === false ? "no" : "";
}

function fromTriState(value: TriState): boolean | null {
  return value === "" ? null : value === "yes";
}

const EMPTY: Values = {
  name: "",
  address: "",
  postal_code: "",
  city: "",
  country: "FI",
  timezone: "Europe/Helsinki",
  latitude: "",
  longitude: "",
  loading_docks: "",
  cold_storage: false,
  temperature_min: "",
  temperature_max: "",
  reefer_plug_count: "",
  booking_required: false,
  max_vehicle_length_m: "",
  side_loading_possible: false,
  forklift_available: "",
  mobile_ramp_available: "",
};

function fromDetail(place: TerminalDetail): Values {
  return {
    name: place.name,
    address: place.address ?? "",
    postal_code: place.postal_code ?? "",
    city: place.city ?? "",
    country: place.country,
    timezone: place.timezone,
    latitude: decimalText(place.latitude),
    longitude: decimalText(place.longitude),
    loading_docks: integerText(place.loading_docks),
    cold_storage: place.cold_storage,
    temperature_min: decimalText(place.temperature_min),
    temperature_max: decimalText(place.temperature_max),
    reefer_plug_count: integerText(place.reefer_plug_count),
    booking_required: place.booking_required,
    max_vehicle_length_m: decimalText(place.max_vehicle_length_m),
    side_loading_possible: place.side_loading_possible,
    forklift_available: triState(place.forklift_available),
    mobile_ramp_available: triState(place.mobile_ramp_available),
  };
}

/** Client-side check of the same rules the API applies (D33, D101, D103). */
export function validateTerminal(values: Values): { errors: FieldErrors; body: TerminalFields | null } {
  const errors: FieldErrors = {};
  const required = "registers.errors.required";
  const name = values.name.trim();
  if (!name) errors.name = required;
  const country = values.country.trim().toUpperCase();
  if (!/^[A-Z]{2}$/.test(country)) errors.country = "registers.errors.country";
  const timezone = values.timezone.trim();
  if (!timezone) errors.timezone = required;
  const postal = values.postal_code.trim();
  if (postal && country === "FI" && !/^\d{5}$/.test(postal)) errors.postal_code = "registers.errors.postalCodeFi";

  const decimal = (field: keyof Values, decimals: number, min: number, max: number): string | null => {
    const value = normalizeDecimal(String(values[field]));
    if (value === null) return null;
    if (!isDecimal(value, decimals) || Number(value) < min || Number(value) > max) {
      errors[field] = "registers.errors.decimalRange";
    }
    return value;
  };
  const latitude = decimal("latitude", 6, -90, 90);
  const longitude = decimal("longitude", 6, -180, 180);
  if ((latitude === null) !== (longitude === null)) {
    errors[latitude === null ? "latitude" : "longitude"] = "registers.errors.coordinatesPair";
  }
  const temperatureMin = values.cold_storage ? decimal("temperature_min", 1, -99, 99) : null;
  const temperatureMax = values.cold_storage ? decimal("temperature_max", 1, -99, 99) : null;
  if (
    temperatureMin !== null &&
    temperatureMax !== null &&
    !errors.temperature_min &&
    !errors.temperature_max &&
    Number(temperatureMin) > Number(temperatureMax)
  ) {
    errors.temperature_max = "registers.errors.temperatureOrder";
  }
  const maxLength = decimal("max_vehicle_length_m", 2, 0.01, 999.99);

  const docksText = values.loading_docks.trim();
  const docks = parseInteger(docksText);
  if (!docksText) errors.loading_docks = required;
  else if (docks === null) errors.loading_docks = "registers.errors.wholeNumber";
  const plugsText = values.reefer_plug_count.trim();
  const plugs = plugsText ? parseInteger(plugsText) : null;
  if (plugsText && plugs === null) errors.reefer_plug_count = "registers.errors.wholeNumber";

  if (Object.keys(errors).length > 0 || docks === null) return { errors, body: null };
  return {
    errors,
    body: {
      name,
      address: values.address.trim() || null,
      postal_code: postal || null,
      city: values.city.trim() || null,
      country,
      timezone,
      latitude,
      longitude,
      loading_docks: docks,
      cold_storage: values.cold_storage,
      // A temperature range belongs to cold storage only (D33).
      temperature_min: temperatureMin,
      temperature_max: temperatureMax,
      reefer_plug_count: plugs,
      booking_required: values.booking_required,
      max_vehicle_length_m: maxLength,
      side_loading_possible: values.side_loading_possible,
      forklift_available: fromTriState(values.forklift_available),
      mobile_ramp_available: fromTriState(values.mobile_ramp_available),
    },
  };
}

/** Add (terminalId null) or edit a terminal. */
export function TerminalForm({
  terminalId,
  onSaved,
  onClose,
}: {
  terminalId: string | null;
  onSaved: () => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [values, setValues] = useState<Values>(EMPTY);
  const [ready, setReady] = useState(terminalId === null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<ErrorKey | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!terminalId) return;
    let cancelled = false;
    api
      .GET("/terminals/{terminal_id}", { params: { path: { terminal_id: terminalId } } })
      .then(({ data }) => {
        if (cancelled) return;
        if (!data) {
          setLoadFailed(true);
          return;
        }
        setValues(fromDetail(data));
        setReady(true);
      })
      .catch(() => {
        if (!cancelled) setLoadFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [terminalId]);

  const set = <K extends keyof Values>(field: K, value: Values[K]) => {
    setValues((old) => ({ ...old, [field]: value }));
  };

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const { errors: found, body } = validateTerminal(values);
    setErrors(found);
    if (!body) {
      setFormError("registers.errors.checkFields");
      return;
    }
    setBusy(true);
    setFormError(null);
    try {
      const result = terminalId
        ? await api.PATCH("/terminals/{terminal_id}", { params: { path: { terminal_id: terminalId } }, body })
        : await api.POST("/terminals", { body });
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

  const text = (field: keyof Values, label: string, extra: { required?: boolean; inputMode?: "decimal" | "numeric"; maxLength?: number; hint?: string; disabled?: boolean } = {}) => (
    <TextField
      label={label}
      value={String(values[field])}
      error={errors[field]}
      {...extra}
      onChange={(v) => {
        set(field, v);
      }}
    />
  );

  return (
    <EditPanel title={terminalId ? t("registers.form.editTerminal") : t("registers.form.addTerminal")} onClose={onClose}>
      {loadFailed ? (
        <p role="alert" className="register-error edit-body">
          {t("registers.errors.loadFailed")}
        </p>
      ) : !ready ? (
        <p role="status" className="muted edit-body">
          {t("registers.loading")}
        </p>
      ) : (
        <form className="edit-form" noValidate onSubmit={(event) => void submit(event)}>
          <div className="edit-body edit-grid">
            {text("name", t("registers.columns.name"), { required: true, maxLength: 200 })}
            {text("address", t("registers.form.address"), { maxLength: 500 })}
            {text("postal_code", t("registers.form.postalCode"), { maxLength: 20 })}
            {text("city", t("registers.columns.city"), { maxLength: 100 })}
            {text("country", t("registers.columns.country"), { required: true, maxLength: 2, hint: t("registers.form.countryHint") })}
            {text("timezone", t("registers.form.timezone"), { required: true, maxLength: 64, hint: t("registers.form.timezoneHint") })}
            {text("latitude", t("registers.form.latitude"), { inputMode: "decimal", hint: t("registers.form.coordinatesHint") })}
            {text("longitude", t("registers.form.longitude"), { inputMode: "decimal" })}
            {text("loading_docks", t("registers.columns.docks"), { required: true, inputMode: "numeric", hint: t("registers.form.docksHint") })}
            {text("reefer_plug_count", t("registers.columns.reeferPlugs"), { inputMode: "numeric" })}
            <CheckField
              label={t("registers.columns.coldStorage")}
              checked={values.cold_storage}
              onChange={(v) => {
                set("cold_storage", v);
              }}
            />
            {values.cold_storage && (
              <>
                {text("temperature_min", t("registers.form.temperatureMin"), { inputMode: "decimal" })}
                {text("temperature_max", t("registers.form.temperatureMax"), { inputMode: "decimal" })}
              </>
            )}
            {text("max_vehicle_length_m", t("registers.form.maxVehicleLength"), { inputMode: "decimal" })}
            <CheckField
              label={t("registers.form.bookingRequired")}
              checked={values.booking_required}
              onChange={(v) => {
                set("booking_required", v);
              }}
            />
            <CheckField
              label={t("registers.form.sideLoading")}
              checked={values.side_loading_possible}
              onChange={(v) => {
                set("side_loading_possible", v);
              }}
            />
            {(["forklift_available", "mobile_ramp_available"] as const).map((field) => (
              <SelectField
                key={field}
                label={t(field === "forklift_available" ? "registers.form.forklift" : "registers.form.mobileRamp")}
                hint={t(field === "forklift_available" ? "registers.form.forkliftHint" : "registers.form.mobileRampHint")}
                value={values[field]}
                options={[
                  { value: "yes", label: t("registers.yes") },
                  { value: "no", label: t("registers.no") },
                ]}
                emptyLabel={t("registers.form.unknown")}
                onChange={(v) => {
                  set(field, v === "yes" || v === "no" ? v : "");
                }}
              />
            ))}
            {terminalId && (
              <div className="edit-wide">
                <ContactsSection subject={{ location_id: terminalId }} />
              </div>
            )}
          </div>
          <FormFooter error={formError} busy={busy} onCancel={onClose} />
        </form>
      )}
    </EditPanel>
  );
}

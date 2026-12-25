import { useCallback, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import { ContactsSection } from "../contacts/ContactsSection";
import { useCanEditRegisters } from "../registers/ArchiveDialog";
import { decimalText, normalizeDecimal } from "../registers/editing";
import { CheckField, SelectField, TextAreaField, TextField } from "../registers/EditPanel";
import { CustomerPicker, type LinkedRow } from "./CustomerPicker";
import type { DuplicateActions } from "./DuplicateNotice";
import { PartyPanel, Section, ShowAllButton } from "./PartyPanel";
import { changedFields, orNull, usePartyForm } from "./usePartyForm";
import { countryCode, useSuggestedTimeZone } from "./useSuggestedTimeZone";

type SiteDetail = components["schemas"]["SiteDetail"];
type SiteFields = Omit<Required<components["schemas"]["SiteCreate"]>, "accepted_duplicates">;

const EMPTY = {
  customer: null as LinkedRow | null,
  name: "",
  country: "FI",
  address: "",
  postal_code: "",
  city: "",
  timezone: "",
  latitude: "",
  longitude: "",
  // "" = not known, which Plan Check treats as OPEN.
  has_loading_dock: "",
  tail_lift_required: "",
  forklift_available: "",
  side_loading_possible: false,
  max_vehicle_length_m: "",
  booking_required: false,
  requires_pickup_reference: false,
  requires_delivery_reference: false,
  note_internal: "",
  note_documents: "",
};
type Values = typeof EMPTY;
type TextKey = { [K in keyof Values]: Values[K] extends string ? K : never }[keyof Values];
type FlagKey = { [K in keyof Values]: Values[K] extends boolean ? K : never }[keyof Values];

const toChoice = (value: boolean | null | undefined) => (value == null ? "" : value ? "yes" : "no");
const fromChoice = (value: string) => (value === "" ? null : value === "yes");

function fromDetail(row: SiteDetail): Values {
  return {
    customer: row.customer,
    name: row.name,
    country: row.country,
    address: row.address ?? "",
    postal_code: row.postal_code ?? "",
    city: row.city ?? "",
    timezone: row.timezone,
    latitude: decimalText(row.latitude),
    longitude: decimalText(row.longitude),
    has_loading_dock: toChoice(row.has_loading_dock),
    tail_lift_required: toChoice(row.tail_lift_required),
    forklift_available: toChoice(row.forklift_available),
    side_loading_possible: row.side_loading_possible,
    max_vehicle_length_m: decimalText(row.max_vehicle_length_m),
    booking_required: row.booking_required,
    requires_pickup_reference: row.requires_pickup_reference,
    requires_delivery_reference: row.requires_delivery_reference,
    note_internal: row.note_internal ?? "",
    note_documents: row.note_documents ?? "",
  };
}

function toBody(v: Values): SiteFields {
  return {
    // An empty one is refused by the backend as required.
    customer_id: v.customer?.id ?? "",
    name: v.name,
    country: v.country.trim().toUpperCase(),
    address: orNull(v.address),
    postal_code: orNull(v.postal_code),
    city: orNull(v.city),
    timezone: v.timezone.trim(),
    latitude: normalizeDecimal(v.latitude),
    longitude: normalizeDecimal(v.longitude),
    has_loading_dock: fromChoice(v.has_loading_dock),
    tail_lift_required: fromChoice(v.tail_lift_required),
    forklift_available: fromChoice(v.forklift_available),
    side_loading_possible: v.side_loading_possible,
    max_vehicle_length_m: normalizeDecimal(v.max_vehicle_length_m),
    booking_required: v.booking_required,
    requires_pickup_reference: v.requires_pickup_reference,
    requires_delivery_reference: v.requires_delivery_reference,
    note_internal: orNull(v.note_internal),
    note_documents: orNull(v.note_documents),
  };
}

/** Add (`siteId` null), edit or read a customer's own place (D93, D138, D148). */
export function SiteForm({
  siteId,
  onSaved,
  onClose,
  initialName = "",
  initialCustomer = null,
  short = false,
  ...duplicates
}: DuplicateActions & {
  siteId: string | null;
  onSaved: (row: SiteDetail) => void;
  onClose: () => void;
  initialName?: string;
  initialCustomer?: LinkedRow | null;
  /** Shows first only what a new site needs (the order's side panel, D149). */
  short?: boolean;
}) {
  const { t } = useTranslation();
  const canEdit = useCanEditRegisters();
  const [zoneByHand, setZoneByHand] = useState(false);
  const [all, setAll] = useState(!short);

  const form = usePartyForm<Values, SiteDetail>({
    id: siteId,
    empty: { ...EMPTY, name: initialName, customer: initialCustomer },
    load: async (id, signal) => (await api.GET("/customer-sites/{site_id}", { params: { path: { site_id: id } }, signal })).data,
    fromDetail,
    save: async (values, saved, accepted) =>
      siteId && saved
        ? api.PATCH("/customer-sites/{site_id}", {
            params: { path: { site_id: siteId } },
            body: { ...changedFields(toBody(values), toBody(saved)), accepted_duplicates: accepted },
          })
        : api.POST("/customer-sites", { body: { ...toBody(values), accepted_duplicates: accepted } }),
    onSaved,
  });
  const { values, set, errors, detail } = form;
  const readOnly = !canEdit || Boolean(detail?.archived_at);
  // A saved site keeps its time zone while its country is the saved one.
  const country = countryCode(values.country);
  const follow = form.ready && !zoneByHand && country !== detail?.country;
  // The place moved but its coordinates did not: km and driving times would use the old place.
  const saved = detail && fromDetail(detail);
  const coordinatesOld =
    saved !== null &&
    values.latitude !== "" &&
    values.latitude === saved.latitude &&
    values.longitude === saved.longitude &&
    (["address", "postal_code", "city", "country"] as const).some((key) => values[key].trim() !== saved[key]);

  useSuggestedTimeZone(
    follow ? country : null,
    useCallback(
      (timezone: string) => {
        set({ timezone });
      },
      // eslint-disable-next-line react-hooks/exhaustive-deps
      [],
    ),
  );

  const text = (field: TextKey, label: string, extra: Partial<Parameters<typeof TextField>[0]> = {}) => (
    <TextField
      label={label}
      value={values[field]}
      error={errors[field]}
      {...extra}
      onChange={(value) => {
        if (field === "timezone") setZoneByHand(true);
        const next = countryCode(value);
        if (field === "country" && !zoneByHand && next !== country) {
          // A suggested time zone was for the old country; the saved country has the saved one.
          set({ country: value, timezone: next === detail?.country ? detail.timezone : "" });
          return;
        }
        set({ [field]: value });
      }}
    />
  );
  const flag = (field: FlagKey, label: string) => (
    <CheckField
      label={label}
      checked={values[field]}
      onChange={(checked) => {
        set({ [field]: checked });
      }}
    />
  );
  const choice = (field: "has_loading_dock" | "tail_lift_required" | "forklift_available", label: string) => (
    <SelectField
      label={label}
      value={values[field]}
      error={errors[field]}
      options={[
        { value: "yes", label: t("registers.yes") },
        { value: "no", label: t("registers.no") },
      ]}
      emptyLabel={t("registers.form.unknown")}
      onChange={(value) => {
        set({ [field]: value });
      }}
    />
  );

  return (
    <PartyPanel
      title={t(siteId === null ? "customers.form.addSite" : readOnly ? "customers.form.viewSite" : "customers.form.editSite")}
      form={form}
      readOnly={readOnly}
      onClose={onClose}
      contacts={siteId !== null && <ContactsSection subject={{ location_id: siteId }} />}
      {...duplicates}
    >
      <Section title={t("customers.form.sections.basic")}>
        <CustomerPicker
          label={t("customers.form.customer")}
          required
          value={values.customer}
          error={errors.customer_id}
          onChange={(customer) => {
            set({ customer });
          }}
        />
        {text("name", t("registers.columns.name"), { required: true, maxLength: 200 })}
      </Section>
      <Section title={t("customers.form.sections.siteAddress")}>
        {text("address", t("registers.form.address"), {
          maxLength: 500,
          hint: values.address.trim() ? undefined : t("customers.form.streetMissing"),
        })}
        {text("postal_code", t("registers.form.postalCode"), { maxLength: 20 })}
        {text("city", t("registers.columns.city"), { required: true, maxLength: 100 })}
        {text("country", t("registers.columns.country"), { required: true, maxLength: 2, hint: t("registers.form.countryHint") })}
        {text("timezone", t("registers.form.timezone"), { required: true, maxLength: 64, hint: t("customers.form.timezoneHint") })}
        {coordinatesOld && (
          <p role="status" className="register-warning edit-wide">
            {t("customers.form.coordinatesOld")}
          </p>
        )}
        {all && (
          <>
            {text("latitude", t("registers.form.latitude"), { inputMode: "decimal", hint: t("registers.form.coordinatesHint") })}
            {text("longitude", t("registers.form.longitude"), { inputMode: "decimal" })}
          </>
        )}
      </Section>
      {all ? (
        <>
          <Section title={t("customers.form.sections.handling")}>
            {choice("has_loading_dock", t("customers.form.dock"))}
            {choice("tail_lift_required", t("customers.form.tailLift"))}
            {choice("forklift_available", t("registers.form.forklift"))}
            {text("max_vehicle_length_m", t("registers.form.maxVehicleLength"), { inputMode: "decimal" })}
            {flag("side_loading_possible", t("registers.form.sideLoading"))}
            {flag("booking_required", t("registers.form.bookingRequired"))}
            {flag("requires_pickup_reference", t("customers.form.pickupReference"))}
            {flag("requires_delivery_reference", t("customers.form.deliveryReference"))}
          </Section>
          <Section title={t("customers.form.sections.notes")}>
            {(["note_internal", "note_documents"] as const).map((field) => (
              <TextAreaField
                key={field}
                label={t(field === "note_internal" ? "customers.form.noteInternal" : "customers.form.noteDocuments")}
                value={values[field]}
                error={errors[field]}
                maxLength={2000}
                onChange={(value) => {
                  set({ [field]: value });
                }}
              />
            ))}
          </Section>
        </>
      ) : (
        <ShowAllButton
          onClick={() => {
            setAll(true);
          }}
        />
      )}
    </PartyPanel>
  );
}

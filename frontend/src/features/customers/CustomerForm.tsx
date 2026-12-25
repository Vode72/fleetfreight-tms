import { useCallback, useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import { ContactsSection } from "../contacts/ContactsSection";
import { hasRole } from "../../auth/roles";
import { useAuth } from "../../auth/useAuth";
import { TIME_TYPES } from "../orders/orderForm";
import { useLoad } from "../orders/useLoad";
import { useCanEditRegisters } from "../registers/ArchiveDialog";
import { decimalText, integerText, normalizeDecimal, parseInteger } from "../registers/editing";
import { CheckField, SelectField, TextAreaField, TextField } from "../registers/EditPanel";
import { CustomerPicker, type LinkedRow } from "./CustomerPicker";
import type { DuplicateActions } from "./DuplicateNotice";
import { PartyPanel, Section, ShowAllButton } from "./PartyPanel";
import { changedFields, orNull, usePartyForm } from "./usePartyForm";
import { countryCode, useSuggestedTimeZone } from "./useSuggestedTimeZone";

type CustomerDetail = components["schemas"]["CustomerDetail"];
type CustomerFields = Omit<Required<components["schemas"]["CustomerPatch"]>, "accepted_duplicates">;
/** The saved customer, with its site when it was made in the same save. */
export type SavedCustomer = CustomerDetail & { site?: components["schemas"]["SiteDetail"] | null };

const EMPTY = {
  name: "",
  business_id: "",
  vat_id: "",
  eori: "",
  country: "FI",
  street: "",
  postal_code: "",
  city: "",
  billing_country: "",
  billing_street: "",
  billing_postal_code: "",
  billing_city: "",
  payment_terms_days: "",
  credit_limit: "",
  note_internal: "",
  note_documents: "",
  default_delivery_time_type: "",
  po_required: false,
  customer_reference_required: false,
  pallet_exchange_agreed: false,
  is_occasional: false,
  default_department_id: "",
  invoice_customer: null as LinkedRow | null,
  create_site: false,
  site_name: "",
  site_timezone: "",
};
type Values = typeof EMPTY;
type TextKey = { [K in keyof Values]: Values[K] extends string ? K : never }[keyof Values];
type FlagKey = { [K in keyof Values]: Values[K] extends boolean ? K : never }[keyof Values];

function fromDetail(row: CustomerDetail): Values {
  return {
    ...EMPTY,
    name: row.name,
    business_id: row.business_id ?? "",
    vat_id: row.vat_id ?? "",
    eori: row.eori ?? "",
    country: row.country,
    street: row.street ?? "",
    postal_code: row.postal_code ?? "",
    city: row.city ?? "",
    billing_country: row.billing_country ?? "",
    billing_street: row.billing_street ?? "",
    billing_postal_code: row.billing_postal_code ?? "",
    billing_city: row.billing_city ?? "",
    payment_terms_days: integerText(row.payment_terms_days),
    credit_limit: decimalText(row.credit_limit),
    note_internal: row.note_internal ?? "",
    note_documents: row.note_documents ?? "",
    default_delivery_time_type: row.default_delivery_time_type ?? "",
    po_required: row.po_required,
    customer_reference_required: row.customer_reference_required,
    pallet_exchange_agreed: row.pallet_exchange_agreed,
    is_occasional: row.is_occasional,
    default_department_id: row.default_department_id ?? "",
    invoice_customer: row.invoice_customer,
  };
}

function toBody(v: Values): CustomerFields {
  return {
    name: v.name,
    business_id: orNull(v.business_id),
    vat_id: orNull(v.vat_id),
    eori: orNull(v.eori),
    country: v.country.trim().toUpperCase(),
    street: orNull(v.street),
    postal_code: orNull(v.postal_code),
    city: orNull(v.city),
    billing_country: orNull(v.billing_country)?.toUpperCase() ?? null,
    billing_street: orNull(v.billing_street),
    billing_postal_code: orNull(v.billing_postal_code),
    billing_city: orNull(v.billing_city),
    payment_terms_days: parseInteger(v.payment_terms_days),
    credit_limit: normalizeDecimal(v.credit_limit.replace(/\s/g, "")),
    note_internal: orNull(v.note_internal),
    note_documents: orNull(v.note_documents),
    default_delivery_time_type: TIME_TYPES.find((type) => type === v.default_delivery_time_type) ?? null,
    po_required: v.po_required,
    customer_reference_required: v.customer_reference_required,
    pallet_exchange_agreed: v.pallet_exchange_agreed,
    is_occasional: v.is_occasional,
    default_department_id: v.default_department_id || null,
    invoice_customer_id: v.invoice_customer?.id ?? null,
  };
}

async function loadDepartments(signal: AbortSignal) {
  const { data } = await api.GET("/lookups/departments", { signal });
  if (!data) throw new Error("departments failed");
  return data.items;
}

/** Add (`customerId` null), edit or read a customer (D122, D141, D142, D148). */
export function CustomerForm({
  customerId,
  onSaved,
  onClose,
  initialName = "",
  short = false,
  ...duplicates
}: DuplicateActions & {
  customerId: string | null;
  onSaved: (row: SavedCustomer) => void;
  onClose: () => void;
  initialName?: string;
  /** Shows first only what a new customer needs (the order's side panel, D149). */
  short?: boolean;
}) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const admin = hasRole(user, ["admin"]);
  const canEdit = useCanEditRegisters();
  const [zoneByHand, setZoneByHand] = useState(false);
  const creditId = useId();
  const [all, setAll] = useState(!short);

  const form = usePartyForm<Values, SavedCustomer>({
    id: customerId,
    empty: { ...EMPTY, name: initialName },
    load: async (id, signal) =>
      (await api.GET("/customers/{customer_id}", { params: { path: { customer_id: id } }, signal })).data,
    fromDetail,
    save: async (values, saved, accepted) => {
      const terms = values.payment_terms_days.trim();
      if (terms && parseInteger(terms) === null) return { payment_terms_days: "registers.errors.wholeNumber" };
      const body = toBody(values);
      if (customerId && saved) {
        return api.PATCH("/customers/{customer_id}", {
          params: { path: { customer_id: customerId } },
          body: { ...changedFields(body, toBody(saved)), accepted_duplicates: accepted },
        });
      }
      return api.POST("/customers", {
        body: {
          ...body,
          name: values.name,
          country: values.country.trim().toUpperCase(),
          po_required: values.po_required,
          customer_reference_required: values.customer_reference_required,
          pallet_exchange_agreed: values.pallet_exchange_agreed,
          is_occasional: values.is_occasional,
          create_site: values.create_site,
          site_name: values.create_site ? orNull(values.site_name) : null,
          site_timezone: values.create_site ? orNull(values.site_timezone) : null,
          accepted_duplicates: accepted,
        },
      });
    },
    onSaved,
  });
  const { values, set, errors, detail } = form;
  const ownCompany = detail?.type === "own_company";
  const readOnly = !canEdit || Boolean(detail?.archived_at) || (ownCompany && !admin);

  useSuggestedTimeZone(
    values.create_site && !zoneByHand ? countryCode(values.country) : null,
    useCallback(
      (timezone: string) => {
        set({ site_timezone: timezone });
      },
      // eslint-disable-next-line react-hooks/exhaustive-deps
      [],
    ),
  );

  const { state: departments } = useLoad("departments", loadDepartments);
  const options = (departments.status === "ok" ? departments.data : []).map((d) => ({ value: d.id, label: d.name }));
  const saved = detail?.default_department;
  // The saved department stays a choice when it is archived or the list did not load.
  if (saved && !options.some((o) => o.value === saved.id)) {
    options.push({ value: saved.id, label: saved.archived ? `${saved.name} (${t("registers.archived")})` : saved.name });
  }

  const text = (field: TextKey, label: string, extra: Partial<Parameters<typeof TextField>[0]> = {}) => (
    <TextField
      label={label}
      value={values[field]}
      error={errors[field]}
      onChange={(value) => {
        set({ [field]: value });
      }}
      {...extra}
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

  return (
    <PartyPanel
      title={t(
        customerId === null
          ? "customers.form.addCustomer"
          : readOnly
            ? "customers.form.viewCustomer"
            : "customers.form.editCustomer",
      )}
      form={form}
      readOnly={readOnly}
      notice={canEdit && ownCompany && !admin ? t("customers.form.ownCompanyAdmin") : null}
      onClose={onClose}
      contacts={customerId !== null && <ContactsSection subject={{ customer_id: customerId }} />}
      {...duplicates}
    >
      <Section title={t("customers.form.sections.basic")}>
        {text("name", t("registers.columns.name"), { required: true, maxLength: 200 })}
        {text("business_id", t("customers.form.businessId"), { maxLength: 40, hint: t("customers.form.businessIdHint") })}
        {all && (
          <>
            {text("vat_id", t("customers.form.vatId"), { maxLength: 20 })}
            {text("eori", t("customers.form.eori"), { maxLength: 20 })}
            {flag("is_occasional", t("customers.form.occasional"))}
          </>
        )}
      </Section>
      <Section title={t("customers.form.sections.address")}>
        {text("street", t("registers.form.address"), {
          maxLength: 200,
          hint: values.create_site && !values.street.trim() ? t("customers.form.streetMissing") : undefined,
        })}
        {text("postal_code", t("registers.form.postalCode"), { maxLength: 20 })}
        {text("city", t("registers.columns.city"), { maxLength: 100, required: values.create_site })}
        {text("country", t("registers.columns.country"), {
          required: true,
          maxLength: 2,
          hint: t("registers.form.countryHint"),
          onChange: (country) => {
            // A suggested time zone was for the old country.
            const moved = countryCode(country) !== countryCode(values.country);
            set(moved && !zoneByHand ? { country, site_timezone: "" } : { country });
          },
        })}
      </Section>
      {customerId === null && (
        <Section title={t("customers.form.sections.newSite")}>
          <div className="edit-wide">{flag("create_site", t("customers.form.createSite"))}</div>
          {values.create_site && (
            <>
              {text("site_name", t("customers.form.siteName"), { maxLength: 200, hint: t("customers.form.siteNameHint") })}
              {text("site_timezone", t("registers.form.timezone"), {
                required: true,
                maxLength: 64,
                hint: t("customers.form.timezoneHint"),
                onChange: (site_timezone) => {
                  setZoneByHand(true);
                  set({ site_timezone });
                },
              })}
            </>
          )}
        </Section>
      )}
      {all ? (
        <>
          <Section title={t("customers.form.sections.orders")}>
            <SelectField
              label={t("customers.form.department")}
              value={values.default_department_id}
              error={errors.default_department_id}
              options={options}
              emptyLabel={t("customers.form.noDepartment")}
              onChange={(value) => {
                set({ default_department_id: value });
              }}
            />
            <SelectField
              label={t("customers.form.timeType")}
              value={values.default_delivery_time_type}
              options={TIME_TYPES.map((type) => ({ value: type, label: t(`orders.timeType.${type}`) }))}
              emptyLabel={t("customers.form.noTimeType")}
              onChange={(value) => {
                set({ default_delivery_time_type: value });
              }}
            />
            <p className="muted edit-wide">{t("customers.form.payerFlagsHint")}</p>
            {flag("po_required", t("customers.form.poRequired"))}
            {flag("customer_reference_required", t("customers.form.referenceRequired"))}
            {flag("pallet_exchange_agreed", t("customers.form.palletExchange"))}
          </Section>
          <Section title={t("customers.form.sections.billing")}>
            {!ownCompany && (
              <CustomerPicker
                label={t("customers.form.invoiceCustomer")}
                hint={t("customers.form.invoiceCustomerHint")}
                withoutOwnCompany
                value={values.invoice_customer}
                error={errors.invoice_customer_id}
                onChange={(invoice_customer) => {
                  set({ invoice_customer });
                }}
              />
            )}
            {text("billing_street", t("customers.form.billingStreet"), { maxLength: 200, hint: t("customers.form.billingHint") })}
            {text("billing_postal_code", t("customers.form.billingPostalCode"), { maxLength: 20 })}
            {text("billing_city", t("customers.form.billingCity"), { maxLength: 100 })}
            {text("billing_country", t("customers.form.billingCountry"), { maxLength: 2 })}
            {text("payment_terms_days", t("customers.form.paymentTerms"), {
              inputMode: "numeric",
              maxLength: 3,
              hint: t("customers.form.paymentTermsHint"),
            })}
            {admin ? (
              text("credit_limit", t("customers.form.creditLimit"), {
                inputMode: "decimal",
                maxLength: 16,
                hint: t("customers.form.creditLimitHint"),
              })
            ) : (
              <div className="edit-field">
                <span id={creditId}>{t("customers.form.creditLimit")}</span>
                <span role="group" aria-labelledby={creditId}>
                  {detail?.credit_limit_visible === false
                    ? t("customers.form.creditLimitHidden")
                    : values.credit_limit || t("customers.form.creditLimitNone")}
                </span>
                <span className="edit-hint">{t("customers.form.creditLimitAdmin")}</span>
              </div>
            )}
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

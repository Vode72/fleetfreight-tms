import { useContext, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import { hasRole } from "../../auth/roles";
import { useAuth } from "../../auth/useAuth";
import { CheckInput, FindingMessages, FormContext, SelectInput, TextArea, TextInput, TimeInput } from "./FormFields";
import { customerOption, placeOption, type CustomerOption } from "./choices";
import { DepartmentField } from "./DepartmentField";
import { EarlierConsignees } from "./EarlierConsignees";
import { DangerousGoodsEditor, LineEditor, TemperatureEditor } from "./GoodsEditors";
import { fieldLabel, placeTypeLabel } from "./labels";
import { LookupField } from "./LookupField";
import type { NewParty } from "./NewPartyPanel";
import { OrdererNote } from "./OrdererNote";
import {
  GOODS_CATEGORIES,
  HIGH_VALUE_CATEGORIES,
  INCOTERMS,
  INCOTERM_VERSION,
  LOAD_TYPES,
  ORDER_TYPES,
  LOAD_UNIT_REQUIREMENTS,
  MEGA_HEIGHT_M,
  TIME_TYPES,
  fieldElementId,
  findingsAt,
  formFreightTerms,
  withDeliveryPlace,
  withIncoterm,
  withTimesRead,
  withWindowValue,
  contactName,
  type ContactChoice,
  type CustomerChoice,
  type InstructionVisibility,
  type OrderForm as Form,
  type PlaceChoice,
  type WindowDraft,
} from "./orderForm";

const LOOKUP_LIMIT = 8;

async function searchCustomers(search: string, signal: AbortSignal): Promise<CustomerOption[]> {
  const { data, error } = await api.GET("/lookups/customers", { params: { query: { search, limit: LOOKUP_LIMIT } }, signal });
  if (error) throw new Error("lookup failed");
  return data.items.map(customerOption);
}

async function searchPlaces(search: string, signal: AbortSignal): Promise<PlaceChoice[]> {
  const { data, error } = await api.GET("/lookups/locations", { params: { query: { search, limit: LOOKUP_LIMIT } }, signal });
  if (error) throw new Error("lookup failed");
  return data.items.map(placeOption);
}

function searchContacts(customerId: string) {
  return async (search: string, signal: AbortSignal): Promise<ContactChoice[]> => {
    const { data, error } = await api.GET("/lookups/contacts", {
      params: { query: { customer_id: customerId, search: search || undefined, limit: LOOKUP_LIMIT } },
      signal,
    });
    if (error) throw new Error("lookup failed");
    return data.items.map((c) => ({ id: c.id, name: contactName(c), archived: false, role: c.role }));
  };
}


function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section className="order-section" aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      {children}
    </section>
  );
}

/**
 * Mega (D139): a checkbox among the load unit's requirements that only shows the minimum internal
 * height field, filled in with a mega trailer's 3.00 m. It is not stored (no mega flag, D75):
 * unticking empties the height. The load unit is checked against it only on a trip.
 */
function MegaRequirement({ form, set }: { form: Form; set: (patch: Partial<Form>) => void }) {
  const { t } = useTranslation();
  // Mega and its height stay together in the first column, so the field reads as Mega's own.
  return (
    <div className="order-mega">
      <CheckInput
        path="mega"
        rule="min_internal_height_m"
        label={t("orders.form.mega")}
        checked={form.mega}
        onChange={(on) => {
          set({ mega: on, min_internal_height_m: on ? MEGA_HEIGHT_M : "" });
        }}
      />
      {form.mega && (
        <TextInput
          path="min_internal_height_m"
          label={fieldLabel(t, "min_internal_height_m")}
          value={form.min_internal_height_m}
          inputMode="decimal"
          hint={t("orders.form.minHeightHint")}
          onChange={(v) => {
            set({ min_internal_height_m: v });
          }}
        />
      )}
    </div>
  );
}

/**
 * Hints from the chosen rows' flags (D120, D138), or nothing. The findings stay the server's.
 * A requirement the field already meets is said plainly, not as a warning.
 */
function hints(items: (string | false | null | undefined)[], met = false): ReactNode {
  const shown = items.filter((x): x is string => Boolean(x));
  if (shown.length === 0) return undefined;
  return shown.map((text) => (
    <span key={text} className={met ? "order-hint" : "order-flag-hint"}>
      {text}
    </span>
  ));
}

function WindowEditor({ stop, value, onChange, place }: { stop: "pickup" | "delivery"; value: WindowDraft; onChange: (value: WindowDraft) => void; place: PlaceChoice | null }) {
  const { t } = useTranslation();
  const { findings } = useContext(FormContext);
  const label = (name: string) => fieldLabel(t, `${stop}_${name}`);
  const parts = ["earliest_date", "earliest_time", "latest_date", "latest_time"] as const;
  return (
    <fieldset className="edit-zone order-window" id={fieldElementId(stop)}>
      <legend>{fieldLabel(t, `${stop}_window`)}</legend>
      {parts.map((name) => {
        const field = {
          path: `${stop}.${name}`,
          rule: stop,
          label: label(name),
          value: value[name],
          onChange: (v: string) => {
            onChange(withWindowValue(value, name, v));
          },
        };
        return name.endsWith("date") ? (
          <TextInput key={name} type="date" {...field} />
        ) : (
          <TimeInput
            key={name}
            {...field}
            onRead={() => {
              onChange(withTimesRead(value));
            }}
          />
        );
      })}
      <div className="edit-wide">
        {/* Said also before a place is chosen: the time never shifts when it is (D143). */}
        <span className="order-hint">{t("orders.form.timeHint")}</span>{" "}
        <span className="order-hint">
          {place ? t("orders.detail.timezoneNote", { timezone: place.timezone }) : t("orders.form.localTime")}
        </span>
        <FindingMessages findings={findingsAt(findings, stop)} />
      </div>
    </fieldset>
  );
}

const enumOptions = <V extends string>(values: readonly V[], label: (v: V) => string) => values.map((value) => ({ value, label: label(value) }));

/**
 * Orderin lomake (D130 thin v1): the sections of the order view as inputs on the same page.
 * `setForm` takes an updater; the page keeps the form and sends it.
 */
export function OrderFormSections({
  form,
  setForm,
  onCreate,
  departmentLocked = false,
}: {
  form: Form;
  setForm: (update: (form: Form) => Form) => void;
  /** Opens the side panel for a new customer, place or contact (D149, D150). */
  onCreate: (request: NewParty) => void;
  /** A confirmed order's department is moved, not edited (D141). */
  departmentLocked?: boolean;
}) {
  const { t } = useTranslation();
  const isAdmin = hasRole(useAuth().user, ["admin"]);
  const { findings } = useContext(FormContext);
  // A field's flag hint gives way to the server's finding on the same field, so it is not said twice.
  const fieldHints = (path: string, items: (string | false | null | undefined)[], value?: string) =>
    findingsAt(findings, path).length > 0 ? undefined : hints(items, Boolean(value?.trim()));
  // The street address tells apart a customer's sites in one city (shown when the search gave it).
  const placeText = (p: PlaceChoice) =>
    [
      placeTypeLabel(t, p.type),
      p.address,
      [p.postal_code, p.city].filter(Boolean).join(" "),
      p.country,
    ]
      .filter(Boolean)
      .join(", ");
  const label = (field: string) => fieldLabel(t, field);
  const set = (patch: Partial<Form>) => {
    setForm((f) => ({ ...f, ...patch }));
  };
  const none = t("orders.none");
  type Party = CustomerOption | CustomerChoice;
  /** "Uusi asiakas": the site saved with it goes to the party's own stop when that is empty. */
  const newCustomer = (stop?: "pickup" | "delivery") => ({
    createLabel: t("orders.form.newCustomer"),
    onCreate: (name: string, onChosen: (row: Party) => void) => {
      onCreate({
        kind: "customers",
        name,
        onChosen,
        onSite: (place) => {
          setForm((f) => {
            if (stop === "pickup" && !f.pickup_location) return { ...f, pickup_location: place };
            if (stop === "delivery" && !f.delivery_location) return withDeliveryPlace(f, place);
            return f;
          });
        },
      });
    },
  });
  const newPlace = (customer: CustomerChoice | null) => ({
    createLabel: t("orders.form.newPlace"),
    onCreate: (name: string, onChosen: (row: PlaceChoice) => void) => {
      onCreate({
        kind: "sites",
        name,
        customer: customer && !customer.archived ? { id: customer.id, name: customer.name, archived: false } : null,
        onChosen,
      });
    },
  });
  // The own company's contacts are an admin's (D150); an archived customer gets no new ones.
  const orderer = form.customer;
  const newContact =
    orderer && !orderer.archived && (isAdmin || !orderer.own_company)
      ? {
          createLabel: t("orders.form.newContact"),
          onCreate: (name: string, onChosen: (row: ContactChoice) => void) => {
            onCreate({ kind: "contacts", name, customerId: orderer.id, onChosen });
          },
        }
      : {};
  // D138: the payer's flags decide (the orderer's while there is no payer).
  const billed = form.payer ?? form.customer;
  // D140: the freight terms follow the payer (as the server will suggest it) and are not entered.
  const freightTerms = formFreightTerms(form);
  const pickup = form.pickup_location;
  const delivery = form.delivery_location;

  return (
    <>
      <Section id="order-basics" title={t("orders.detail.sections.basics")}>
        <div className="edit-grid order-form-grid">
          <SelectInput
            path="order_type"
            label={label("order_type")}
            value={form.order_type}
            options={enumOptions(ORDER_TYPES, (v) => t(`orders.orderType.${v}`))}
            onChange={(v) => {
              if (v !== "") set({ order_type: v });
            }}
          />
          <SelectInput
            path="load_type"
            label={label("load_type")}
            value={form.load_type}
            emptyLabel={none}
            options={enumOptions(LOAD_TYPES, (v) => v)}
            onChange={(v) => {
              set({ load_type: v });
            }}
          />
          <LookupField<CustomerOption | CustomerChoice>
            path="customer_id"
            {...newCustomer()}
            label={label("customer_id")}
            value={form.customer}
            clearable={false}
            search={searchCustomers}
            describe={(c) => ("place" in c ? c.place : null)}
            onChange={(c) => {
              setForm((f) => {
                const same = c?.id === f.customer?.id;
                // The old orderer's contact goes; the new one's primary contact for orders is filled
                // in (D150), and can be changed or cleared.
                const offered = c && "orders_contact" in c ? c.orders_contact : null;
                const next: Form = { ...f, customer: c, contact: same ? f.contact : offered };
                // A suggested payer follows the orderer: the server suggests it again on save, so
                // the old one (and its flags as hints) no longer applies (D138, D140).
                if (!same && f.payer_source !== "manual") next.payer = null;
                // So does a suggested department (D141).
                if (!same && !departmentLocked && f.department_source !== "manual") {
                  next.department = null;
                  next.department_source = null;
                }
                // POST fills it too (D80); the form shows the orderer's default at once.
                if (c && "default_delivery_time_type" in c && c.default_delivery_time_type && f.delivery_time_type === "")
                  next.delivery_time_type = c.default_delivery_time_type;
                return next;
              });
            }}
          />
          {form.customer && <OrdererNote customerId={form.customer.id} />}
          {form.customer ? (
            <LookupField<ContactChoice>
              path="contact_id"
              {...newContact}
              label={label("contact_id")}
              value={form.contact}
              minSearch={0}
              searchKey={form.customer.id}
              search={searchContacts(form.customer.id)}
              describe={(c) => (c.role ? t(`contacts.role.${c.role}`) : null)}
              onChange={(c) => {
                set({ contact: c });
              }}
            />
          ) : (
            <div className="edit-field">
              <span className="order-filter-label">{label("contact_id")}</span>
              <span className="muted">{t("orders.form.contactNeedsCustomer")}</span>
            </div>
          )}
          <LookupField<CustomerOption | CustomerChoice>
            path="payer_customer_id"
            {...newCustomer()}
            label={label("payer_customer_id")}
            value={form.payer}
            search={searchCustomers}
            describe={(c) => ("place" in c ? c.place : null)}
            hint={
              <>
                <span>{t(form.payer_source === "manual" ? "orders.form.payerManual" : "orders.form.payerDerived")}</span>
                {form.payer_source === "manual" && (
                  <button
                    type="button"
                    className="order-link-button"
                    onClick={() => {
                      set({ payer_source: "order_rule" });
                    }}
                  >
                    {t("orders.form.useSuggestedPayer")}
                  </button>
                )}
              </>
            }
            onChange={(c) => {
              set(c ? { payer: c, payer_source: "manual" } : { payer: null, payer_source: "order_rule" });
            }}
          />
          <DepartmentField form={form} set={set} locked={departmentLocked} />
          <LookupField<CustomerOption | CustomerChoice>
            path="shipper_customer_id"
            {...newCustomer("pickup")}
            label={label("shipper_customer_id")}
            value={form.shipper}
            search={searchCustomers}
            describe={(c) => ("place" in c ? c.place : null)}
            onChange={(c) => {
              set({ shipper: c });
            }}
          />
          <LookupField<CustomerOption | CustomerChoice>
            path="consignee_customer_id"
            {...newCustomer("delivery")}
            label={label("consignee_customer_id")}
            value={form.consignee}
            search={searchCustomers}
            describe={(c) => ("place" in c ? c.place : null)}
            onChange={(c) => {
              set({ consignee: c });
            }}
          />
          {form.shipper && (
            <EarlierConsignees
              shipperId={form.shipper.id}
              onChoose={(consignee, place) => {
                setForm((f) => ({ ...withDeliveryPlace(f, place), consignee }));
              }}
            />
          )}
          <TextInput
            path="customer_reference"
            label={label("customer_reference")}
            value={form.customer_reference}
            maxLength={100}
            hint={fieldHints("customer_reference", [billed?.customer_reference_required && t("orders.form.hint.customerReferenceRequired")], form.customer_reference)}
            onChange={(v) => {
              set({ customer_reference: v });
            }}
          />
          <TextInput
            path="po_number"
            label={label("po_number")}
            value={form.po_number}
            maxLength={100}
            hint={fieldHints("po_number", [billed?.po_required && t("orders.form.hint.poRequired")], form.po_number)}
            onChange={(v) => {
              set({ po_number: v });
            }}
          />
          <SelectInput
            path="incoterm_code"
            label={label("incoterm_code")}
            value={form.incoterm_code}
            emptyLabel={none}
            options={enumOptions(INCOTERMS, (v) => v)}
            hint={
              // Information, not a flag: the version and the freight terms the term gives (D140).
              <span>
                {[
                  t("orders.form.hint.incotermVersion", { version: INCOTERM_VERSION }),
                  freightTerms && t("orders.form.hint.freightTerms", { terms: t(`orders.freightTerms.${freightTerms}`) }),
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </span>
            }
            onChange={(v) => {
              setForm((f) => withIncoterm(f, v));
            }}
          />
          {form.incoterm_code !== "" && (
            <TextInput
              path="incoterm_place"
              label={label("incoterm_place")}
              value={form.incoterm_place}
              maxLength={100}
              onChange={(v) => {
                set({ incoterm_place: v, incoterm_place_by_hand: true });
              }}
            />
          )}
        </div>
      </Section>

      <Section id="order-stops" title={t("orders.detail.sections.pickupDelivery")}>
        <div className="order-stops">
          <div className="order-form-stop">
            <h3>{t("orders.columns.pickup")}</h3>
            <LookupField<PlaceChoice>
              path="pickup_location_id"
              {...newPlace(form.shipper)}
              label={label("pickup_location_id")}
              value={pickup}
              search={searchPlaces}
              describe={placeText}
              hint={
                hints([
                    pickup?.booking_required && t("orders.form.hint.bookingRequired"),
                    pickup?.requires_pickup_reference && t("orders.form.hint.pickupReferenceRequired"),
                  ])
              }
              onChange={(p) => {
                set({ pickup_location: p });
              }}
            />
            <WindowEditor
              stop="pickup"
              value={form.pickup}
              place={pickup}
              onChange={(w) => {
                set({ pickup: w });
              }}
            />
            <TextInput
              path="pickup_reference"
              label={label("pickup_reference")}
              value={form.pickup_reference}
              maxLength={100}
              hint={fieldHints("pickup_reference", [pickup?.requires_pickup_reference && t("orders.form.hint.pickupReferenceRequired")], form.pickup_reference)}
              onChange={(v) => {
                set({ pickup_reference: v });
              }}
            />
            <TextArea
              path="pickup_instruction"
              label={label("pickup_instruction")}
              value={form.pickup_instruction}
              onChange={(v) => {
                set({ pickup_instruction: v });
              }}
            />
            <SelectInput<InstructionVisibility>
              path="pickup_instruction_visibility"
              label={label("pickup_instruction_visibility")}
              value={form.pickup_instruction_visibility}
              options={enumOptions(["internal", "print"] as const, (v) => t(`orders.visibility.${v}`))}
              onChange={(v) => {
                if (v !== "") set({ pickup_instruction_visibility: v });
              }}
            />
          </div>
          <div className="order-form-stop">
            <h3>{t("orders.columns.delivery")}</h3>
            <LookupField<PlaceChoice>
              path="delivery_location_id"
              {...newPlace(form.consignee)}
              label={label("delivery_location_id")}
              value={delivery}
              search={searchPlaces}
              describe={placeText}
              hint={
                hints([
                    delivery?.booking_required && t("orders.form.hint.bookingRequired"),
                    delivery?.requires_delivery_reference && t("orders.form.hint.deliveryReferenceRequired"),
                  ])
              }
              onChange={(p) => {
                setForm((f) => withDeliveryPlace(f, p));
              }}
            />
            <WindowEditor
              stop="delivery"
              value={form.delivery}
              place={delivery}
              onChange={(w) => {
                set({ delivery: w });
              }}
            />
            <SelectInput
              path="delivery_time_type"
              label={label("delivery_time_type")}
              value={form.delivery_time_type}
              emptyLabel={none}
              options={enumOptions(TIME_TYPES, (v) => t(`orders.timeType.${v}`))}
              onChange={(v) => {
                set({ delivery_time_type: v });
              }}
            />
            <TextInput
              path="delivery_reference"
              label={label("delivery_reference")}
              value={form.delivery_reference}
              maxLength={100}
              hint={fieldHints("delivery_reference", [delivery?.requires_delivery_reference && t("orders.form.hint.deliveryReferenceRequired")], form.delivery_reference)}
              onChange={(v) => {
                set({ delivery_reference: v });
              }}
            />
            <TextArea
              path="delivery_instruction"
              label={label("delivery_instruction")}
              value={form.delivery_instruction}
              onChange={(v) => {
                set({ delivery_instruction: v });
              }}
            />
            <SelectInput<InstructionVisibility>
              path="delivery_instruction_visibility"
              label={label("delivery_instruction_visibility")}
              value={form.delivery_instruction_visibility}
              options={enumOptions(["internal", "print"] as const, (v) => t(`orders.visibility.${v}`))}
              onChange={(v) => {
                if (v !== "") set({ delivery_instruction_visibility: v });
              }}
            />
            <CheckInput
              path="delivery_notice_required"
              label={label("delivery_notice_required")}
              checked={form.requirements.delivery_notice_required}
              onChange={(v) => {
                set({ requirements: { ...form.requirements, delivery_notice_required: v } });
              }}
            />
          </div>
        </div>
      </Section>

      <Section id="order-goods" title={t("orders.detail.sections.goods")}>
        <div className="edit-grid order-form-grid">
          <SelectInput
            path="goods_category"
            label={label("goods_category")}
            value={form.goods_category}
            emptyLabel={none}
            options={enumOptions(GOODS_CATEGORIES, (v) => t(`orders.goodsCategory.${v}`))}
            onChange={(v) => {
              set({ goods_category: v });
            }}
          />
          <SelectInput
            path="high_value_category"
            label={label("high_value_category")}
            value={form.high_value_category}
            emptyLabel={none}
            options={enumOptions(HIGH_VALUE_CATEGORIES, (v) => t(`orders.highValueCategory.${v}`))}
            onChange={(v) => {
              set({ high_value_category: v });
            }}
          />
          {/* Money as the typed decimal string, never a float (CLAUDE.md rule 3). */}
          <TextInput
            path="declared_value"
            label={t("orders.form.declaredAmount")}
            value={form.declared_amount}
            inputMode="decimal"
            onChange={(v) => {
              set({ declared_amount: v });
            }}
          />
          <TextInput
            path="declared_value_currency"
            rule="declared_value"
            label={t("orders.form.declaredCurrency")}
            value={form.declared_currency}
            maxLength={3}
            onChange={(v) => {
              set({ declared_currency: v });
            }}
          />
          {/* D139: the load unit's requirements under one heading; customs is the order's own (D48). */}
          <fieldset className="edit-zone edit-wide" id="order-field-requirements">
            <legend>{label("requirements")}</legend>
            {LOAD_UNIT_REQUIREMENTS.map((name) => (
              <CheckInput
                key={name}
                path={name}
                label={label(name)}
                checked={form.requirements[name]}
                onChange={(v) => {
                  set({ requirements: { ...form.requirements, [name]: v } });
                }}
              />
            ))}
            <MegaRequirement form={form} set={set} />
          </fieldset>
          <CheckInput
            path="customs_required"
            label={label("customs_required")}
            checked={form.requirements.customs_required}
            onChange={(v) => {
              set({ requirements: { ...form.requirements, customs_required: v } });
            }}
          />
        </div>
        <LineEditor form={form} setForm={setForm} />
        <DangerousGoodsEditor form={form} setForm={setForm} />
        <TemperatureEditor form={form} setForm={setForm} />
      </Section>

      <Section id="order-notes" title={t("orders.detail.sections.notes")}>
        <div className="edit-grid order-form-grid">
          <TextArea
            path="note_internal"
            label={label("note_internal")}
            value={form.note_internal}
            onChange={(v) => {
              set({ note_internal: v });
            }}
          />
          <TextArea
            path="note_carrier"
            label={label("note_carrier")}
            value={form.note_carrier}
            onChange={(v) => {
              set({ note_carrier: v });
            }}
          />
          <TextArea
            path="note_freight_exchange"
            label={label("note_freight_exchange")}
            value={form.note_freight_exchange}
            onChange={(v) => {
              set({ note_freight_exchange: v });
            }}
          />
        </div>
      </Section>
    </>
  );
}

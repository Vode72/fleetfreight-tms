import type { components } from "../../api/schema";
import { contactName, type ContactChoice, type CustomerChoice, type PlaceChoice, type TimeType } from "./orderForm";

type Schemas = components["schemas"];

/** A customer to choose, with what it gives as the orderer: default delivery time type (D80), contact (D150). */
export type CustomerOption = CustomerChoice & {
  place: string | null;
  default_delivery_time_type: TimeType | null;
  orders_contact: ContactChoice | null;
};

/** The primary contact for orders as the order form keeps it. */
export function ordersContact(row: Schemas["OrdersContact"]): ContactChoice {
  return { id: row.id, name: contactName(row), archived: false, role: "orders" };
}

/** An active customer from a lookup, or one just saved, as the order form keeps it. */
export function customerOption(row: Schemas["CustomerLookup"] | Schemas["OrdererLookup"] | Schemas["CustomerDetail"]): CustomerOption {
  return {
    id: row.id,
    name: row.name,
    archived: false,
    po_required: row.po_required,
    customer_reference_required: row.customer_reference_required,
    own_company: row.type === "own_company",
    default_delivery_time_type: row.default_delivery_time_type ?? null,
    orders_contact: "orders_contact" in row && row.orders_contact ? ordersContact(row.orders_contact) : null,
    place: [row.city, row.country].filter(Boolean).join(", "),
  };
}

/** An active place from a lookup, or a customer's site just saved. */
export function placeOption(row: Schemas["LocationLookup"] | Schemas["SiteDetail"]): PlaceChoice {
  return {
    id: row.id,
    name: row.name,
    archived: false,
    city: row.city ?? null,
    country: row.country,
    timezone: row.timezone,
    address: row.address ?? null,
    postal_code: row.postal_code ?? null,
    type: "type" in row ? row.type : "customer_site",
    booking_required: row.booking_required,
    requires_pickup_reference: row.requires_pickup_reference,
    requires_delivery_reference: row.requires_delivery_reference,
  };
}

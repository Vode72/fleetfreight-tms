import type { components } from "../../api/schema";

export type OrderStatus = components["schemas"]["OrderStatus"];

/** Every Order status in chain order (D50, D124, D131). */
export const ORDER_STATUSES: readonly OrderStatus[] = [
  "draft",
  "quote",
  "quoted",
  "received",
  "open",
  "routed",
  "planned",
  "in_transit",
  "delivered",
  "invoiced",
  "cancelled",
  "rejected",
];

/** D51 colour groups; the CSS tokens are `--status-<group>` and `--status-<group>-bg`. */
export type StatusGroup = "open" | "planned" | "in-progress" | "delivered" | "invoiced" | "cancelled";

/**
 * Order status → D51 colour group. Draft, quote, quoted and received belong to Open (D124, D131),
 * rejected to Cancelled. Order has no Confirmed group (that is Trip and Job).
 */
export const STATUS_GROUP: Readonly<Record<OrderStatus, StatusGroup>> = {
  draft: "open",
  quote: "open",
  quoted: "open",
  received: "open",
  open: "open",
  routed: "open",
  planned: "planned",
  in_transit: "in-progress",
  delivered: "delivered",
  invoiced: "invoiced",
  cancelled: "cancelled",
  rejected: "cancelled",
};

import { useEffect, useState } from "react";

import { api } from "../../api/client";
import type { components } from "../../api/schema";
import { useDebouncedValue } from "../registers/useRegisterList";
import type { OrderForm } from "./orderForm";

type Choices = components["schemas"]["RequiredFieldsRequest"];

const DELAY_MS = 300;
const NONE: ReadonlySet<string> = new Set();

function choicesOf(form: OrderForm): Choices {
  return {
    order_type: form.order_type,
    load_type: form.load_type || null,
    customer_id: form.customer?.id ?? null,
    payer_customer_id: form.payer?.id ?? null,
    payer_source: form.payer_source,
    shipper_customer_id: form.shipper?.id ?? null,
    consignee_customer_id: form.consignee?.id ?? null,
    incoterm_code: form.incoterm_code || null,
    delivery_time_type: form.delivery_time_type || null,
    lines: form.lines.map((line) => ({ pallet_type: line.pallet_type || null })),
    dangerous_goods: form.dangerous_goods.map((dg) => ({
      limited_quantity: dg.limited_quantity,
      excepted_quantity: dg.excepted_quantity,
    })),
  };
}

/**
 * The fields the confirmation requires with the form's present choices (D149), as the server
 * says. The marks only help: while an answer is awaited the earlier ones stay, and when it fails
 * there are none and the work goes on.
 */
export function useRequiredFields(form: OrderForm | null): ReadonlySet<string> {
  const choices = useDebouncedValue(form ? JSON.stringify(choicesOf(form)) : "", DELAY_MS);
  const [fields, setFields] = useState(NONE);

  useEffect(() => {
    if (choices === "") return;
    const controller = new AbortController();
    api
      .POST("/orders/required-fields", { body: JSON.parse(choices) as Choices, signal: controller.signal })
      .then(({ data }) => {
        if (!controller.signal.aborted) setFields(data ? new Set(data.fields) : NONE);
      })
      .catch(() => {
        if (!controller.signal.aborted) setFields(NONE);
      });
    return () => {
      controller.abort();
    };
  }, [choices]);

  return form ? fields : NONE;
}

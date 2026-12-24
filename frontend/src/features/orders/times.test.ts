import { describe, expect, it } from "vitest";

import { emptyForm, readForm, withTimesRead } from "./orderForm";
import { isClearTime, parseClock, parseClockRange } from "./times";

describe("times as typed", () => {
  it.each([
    ["7", "07:00"],
    ["07", "07:00"],
    ["15", "15:00"],
    ["730", "07:30"],
    ["0730", "07:30"],
    ["7:30", "07:30"],
    ["7.30", "07:30"],
    [" 23:59 ", "23:59"],
    ["0", "00:00"],
  ])("reads %s as %s", (text, time) => {
    expect(parseClock(text)).toBe(time);
  });

  it.each(["24", "73", "760", "7:3", "7:", "73000", "7am", "-7", "7-", "7-15-18", "7-25", "noon"])("does not guess %s", (text) => {
    expect(parseClock(text)).toBeNull();
    expect(parseClockRange(text)).toBeNull();
    expect(isClearTime(text)).toBe(false);
  });

  it("reads a range", () => {
    expect(parseClockRange("7-15")).toEqual(["07:00", "15:00"]);
    expect(parseClockRange("730 – 15:15")).toEqual(["07:30", "15:15"]);
    expect(isClearTime("")).toBe(true);
  });
});

describe("the times of a window", () => {
  const window = { ...emptyForm().pickup, earliest_date: "2026-12-30", latest_date: "2026-12-30" };

  it("a range typed in either field fills both", () => {
    const both = { earliest_time: "07:00", latest_time: "15:00" };
    expect(withTimesRead({ ...window, earliest_time: "7-15", latest_time: "12" })).toMatchObject(both);
    expect(withTimesRead({ ...window, latest_time: "7-15" })).toMatchObject(both);
    expect(withTimesRead({ ...window, earliest_time: "7", latest_time: "?" })).toMatchObject({ earliest_time: "07:00", latest_time: "?" });
  });

  it("are read also when the form is sent straight from the field, and an unclear one is not sent", () => {
    const customer = { id: "c1", name: "Demo A Oy", archived: false, po_required: false, customer_reference_required: false, own_company: false };
    const form = { ...emptyForm(), customer, pickup: { ...window, earliest_time: "730-9" } };
    expect(readForm(form).input?.pickup).toMatchObject({ earliest_time: "07:30", latest_time: "09:00" });
    expect(readForm({ ...form, delivery: { ...window, latest_time: "7pm" } })).toEqual({ input: null, invalid: ["delivery.latest_time"] });
  });
});

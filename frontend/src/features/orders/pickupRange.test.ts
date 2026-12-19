import { describe, expect, it } from "vitest";

import { localIsoDate, pickupRange } from "./pickupRange";

// Local time 23:30 on 31 Dec: a UTC-based date would already be 1 Jan in zones east of UTC
// and still 31 Dec west of it; the local date is always 31 Dec.
const NEW_YEARS_EVE = new Date(2026, 11, 31, 23, 30);

describe("pickupRange", () => {
  it("uses the local calendar day", () => {
    expect(localIsoDate(NEW_YEARS_EVE)).toBe("2026-12-31");
  });

  it("maps the presets to API ranges", () => {
    expect(pickupRange("all", {}, NEW_YEARS_EVE)).toEqual({});
    expect(pickupRange("today", {}, NEW_YEARS_EVE)).toEqual({ pickup_from: "2026-12-31", pickup_to: "2026-12-31" });
    expect(pickupRange("tomorrow", {}, NEW_YEARS_EVE)).toEqual({ pickup_from: "2027-01-01", pickup_to: "2027-01-01" });
    expect(pickupRange("week", {}, NEW_YEARS_EVE)).toEqual({ pickup_from: "2026-12-31", pickup_to: "2027-01-06" });
  });

  it("passes a custom range with open ends", () => {
    expect(pickupRange("custom", { pickup_from: "2026-12-20" }, NEW_YEARS_EVE)).toEqual({ pickup_from: "2026-12-20" });
    expect(pickupRange("custom", { pickup_to: "2026-12-24" }, NEW_YEARS_EVE)).toEqual({ pickup_to: "2026-12-24" });
    expect(pickupRange("custom", {}, NEW_YEARS_EVE)).toEqual({});
  });

  it("counts a week across a daylight saving change by calendar days", () => {
    // EU summer time starts on 29 March 2026.
    expect(pickupRange("week", {}, new Date(2026, 2, 26, 12))).toEqual({
      pickup_from: "2026-03-26",
      pickup_to: "2026-04-01",
    });
  });
});

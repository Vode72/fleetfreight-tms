import { describe, expect, it } from "vitest";

import { formatDate, formatPlace, formatWindow } from "./format";

const NOW = new Date(2026, 11, 19);

function window(earliest_date: string | null, earliest_time: string | null, latest_date: string | null, latest_time: string | null) {
  return { earliest_date, earliest_time, latest_date, latest_time };
}

describe("order formatting", () => {
  it("shows the year only outside the current year", () => {
    expect(formatDate("2026-12-15", "fi", NOW)).toBe("15.12.");
    expect(formatDate("2027-01-04", "fi", NOW)).toBe("4.1.2027");
  });

  it("formats windows on one day, across days and with one end", () => {
    expect(formatWindow(window("2026-12-15", "06:00:00", "2026-12-15", "12:00:00"), "fi", NOW)).toBe("15.12. 06:00–12:00");
    expect(formatWindow(window("2026-12-15", "06:00:00", "2026-12-16", "12:00:00"), "fi", NOW)).toBe(
      "15.12. 06:00 – 16.12. 12:00",
    );
    expect(formatWindow(window("2026-12-17", "08:00:00", "2026-12-17", "08:00:00"), "fi", NOW)).toBe("17.12. 08:00");
    expect(formatWindow(window("2026-12-15", null, "2026-12-15", null), "fi", NOW)).toBe("15.12.");
    expect(formatWindow(window("2026-12-15", null, null, null), "fi", NOW)).toBe("15.12.");
    expect(formatWindow(window(null, null, null, null), "fi", NOW)).toBeNull();
  });

  it("joins the known parts of a place", () => {
    expect(formatPlace({ name: "Demo Site", city: null, country: "DE" })).toBe("Demo Site, DE");
    expect(formatPlace({ name: null, city: null, country: null })).toBeNull();
  });
});

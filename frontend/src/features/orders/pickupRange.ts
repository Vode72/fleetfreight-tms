/** Pickup date filter of the order list (D130, refined by Toni for 2C-1c-1). */
export const PICKUP_PRESETS = ["all", "today", "tomorrow", "week", "custom"] as const;
export type PickupPreset = (typeof PICKUP_PRESETS)[number];

export function isPickupPreset(value: string | null): value is PickupPreset {
  return PICKUP_PRESETS.some((preset) => preset === value);
}

/** `YYYY-MM-DD` of a date in the user's local time zone (not UTC: "today" is the user's day). */
export function localIsoDate(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${String(date.getFullYear())}-${month}-${day}`;
}

function addDays(date: Date, days: number): Date {
  // Calendar arithmetic on local dates, so a daylight saving change never skips or repeats a day.
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);
}

export interface PickupRange {
  pickup_from?: string;
  pickup_to?: string;
}

/**
 * The API range for a preset. "Week" is today and the next 6 days. A custom range passes the
 * user's dates as they are (either end may be open); `now` is injectable for tests.
 */
export function pickupRange(preset: PickupPreset, custom: PickupRange = {}, now: Date = new Date()): PickupRange {
  switch (preset) {
    case "all":
      return {};
    case "today": {
      const today = localIsoDate(now);
      return { pickup_from: today, pickup_to: today };
    }
    case "tomorrow": {
      const tomorrow = localIsoDate(addDays(now, 1));
      return { pickup_from: tomorrow, pickup_to: tomorrow };
    }
    case "week":
      return { pickup_from: localIsoDate(now), pickup_to: localIsoDate(addDays(now, 6)) };
    case "custom":
      return {
        ...(custom.pickup_from ? { pickup_from: custom.pickup_from } : {}),
        ...(custom.pickup_to ? { pickup_to: custom.pickup_to } : {}),
      };
  }
}

/**
 * Clock times as a dispatcher types them (D149): `7` is 07:00, `730` is 07:30 and `7-15` is a
 * range that fills both times of a window. Only reads the text; whether the window is right is
 * the server's to say.
 */
export function parseClock(text: string): string | null {
  const match = /^(\d{1,2})(?:[:.]?(\d{2}))?$/.exec(text.trim());
  if (!match) return null;
  const [, hours = "", minutes = "00"] = match;
  if (Number(hours) > 23 || Number(minutes) > 59) return null;
  return `${hours.padStart(2, "0")}:${minutes}`;
}

/** `7-15`, `7:30 – 15`: both times, or null when the text is no range or an end is unclear. */
export function parseClockRange(text: string): [string, string] | null {
  const parts = text.split(/[-–—]/);
  if (parts.length !== 2) return null;
  const [start, end] = parts.map(parseClock);
  return start && end ? [start, end] : null;
}

/** Nothing typed, a time or a range; anything else is unclear and never guessed. */
export function isClearTime(text: string): boolean {
  return text.trim() === "" || parseClock(text) !== null || parseClockRange(text) !== null;
}

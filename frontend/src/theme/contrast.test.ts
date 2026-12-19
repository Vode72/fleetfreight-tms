import { describe, expect, it } from "vitest";

import { THEMES } from "./theme";
import css from "./tokens.css?raw";

/** Translucent tokens (scrims) that are not a text or control colour and so have no contrast pair. */
const NON_CONTRAST_TOKENS = new Set(["--overlay-bg"]);

/** Extracts `--name: #rrggbb;` declarations from the block of one theme. */
function themeTokens(theme: string): Record<string, string> {
  const block = new RegExp(`\\[data-theme="${theme}"\\]\\s*\\{([\\s\\S]*?)\\n\\}`).exec(css)?.[1];
  if (block === undefined) throw new Error(`Theme block not found: ${theme}`);
  const tokens: Record<string, string> = {};
  for (const [, name, value] of block.matchAll(/(--[\w-]+):\s*([^;]+);/g)) {
    if (name === undefined || value === undefined) continue;
    const trimmed = value.trim();
    // A colour written in any other form would silently drop out of the checks below.
    if (NON_CONTRAST_TOKENS.has(name)) continue;
    if (/^(#|rgb|hsl|hwb|lab|lch|oklab|oklch|color\()/i.test(trimmed) && !/^#[0-9a-fA-F]{6}$/.test(trimmed)) {
      throw new Error(`${theme} ${name}: write colour tokens as #rrggbb, got "${trimmed}"`);
    }
    if (/^#[0-9a-fA-F]{6}$/.test(trimmed)) tokens[name] = trimmed;
  }
  return tokens;
}

function luminance(hex: string): number {
  const channels = [1, 3, 5].map((i) => {
    const v = parseInt(hex.slice(i, i + 2), 16) / 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * (channels[0] ?? 0) + 0.7152 * (channels[1] ?? 0) + 0.0722 * (channels[2] ?? 0);
}

function contrastRatio(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return ((hi ?? 0) + 0.05) / ((lo ?? 0) + 0.05);
}

/** Every surface text or controls can sit on (I97: page, panel, header, field, hover, selection). */
const SURFACES = [
  "--bg-main",
  "--panel-bg",
  "--panel-header",
  "--input-bg",
  "--surface-hover",
  "--surface-selected",
] as const;
/** Surfaces that cards, tables and panels sit on, i.e. where a decorative border must show. */
const CARD_SURFACES = ["--bg-main", "--panel-bg"] as const;
/** Text colours: WCAG 2.2 AA 1.4.3, 4.5:1 for body text on every surface. */
const TEXT = ["--text-main", "--text-muted", "--text-muted-strong", "--accent-text"] as const;
/** Non-text UI colours (field and button borders, accent fills, focus ring): 1.4.11, 3:1 on every surface. */
const UI = ["--border-strong", "--accent", "--focus-ring"] as const;
/**
 * Decorative separator (card and table borders): WCAG sets no minimum, so the project rule is
 * 2:1 on the surfaces cards sit on, to keep cards visibly apart (I97).
 */
const DECORATIVE_BORDER_MINIMUM = 2;
const STATUSES = ["open", "planned", "confirmed", "in-progress", "delivered", "invoiced", "cancelled"];
const SEVERITIES = ["red", "orange", "yellow"];
const BADGES = ["adr", "gdp", "thermo"];
const CAPACITY = ["ok", "warn", "over"];

type Pair = [foreground: string, background: string, minimum: number];

function pairsFor(): Pair[] {
  const pairs: Pair[] = [];
  for (const surface of SURFACES) {
    for (const text of TEXT) pairs.push([text, surface, 4.5]);
    for (const ui of UI) pairs.push([ui, surface, 3]);
  }
  for (const surface of CARD_SURFACES) pairs.push(["--border", surface, DECORATIVE_BORDER_MINIMUM]);
  pairs.push(["--accent-contrast", "--accent", 4.5]);
  // Semantic colours as text: on their own tint, on panels and on the page.
  const semantic = [
    ...STATUSES.map((s) => `--status-${s}`),
    ...SEVERITIES.map((s) => `--severity-${s}`),
    ...BADGES.map((b) => `--badge-${b}`),
  ];
  for (const token of semantic) {
    pairs.push([token, `${token}-bg`, 4.5], [token, "--panel-bg", 4.5], [token, "--bg-main", 4.5]);
  }
  // Capacity bars are graphics: 3:1 on their track and on the surfaces around them.
  for (const c of CAPACITY) {
    for (const bg of ["--capacity-track", "--panel-bg", "--bg-main"]) pairs.push([`--capacity-${c}`, bg, 3]);
  }
  return pairs;
}

describe.each(THEMES)("contrast in %s", (theme) => {
  const tokens = themeTokens(theme);

  it("defines every token the other themes define", () => {
    const other = THEMES.find((t) => t !== theme);
    if (other === undefined) throw new Error("expected two themes");
    expect(Object.keys(tokens).sort()).toEqual(Object.keys(themeTokens(other)).sort());
  });

  it("checks every colour token of the theme in at least one pair", () => {
    const covered = new Set(pairsFor().flat().filter((v): v is string => typeof v === "string"));
    expect(Object.keys(tokens).filter((name) => !covered.has(name))).toEqual([]);
  });

  it.each(pairsFor())("%s on %s is at least %s:1", (fg, bg, minimum) => {
    const foreground = tokens[fg];
    const background = tokens[bg];
    if (foreground === undefined || background === undefined) throw new Error(`Missing token ${fg} or ${bg}`);
    expect(contrastRatio(foreground, background)).toBeGreaterThanOrEqual(minimum);
  });
});

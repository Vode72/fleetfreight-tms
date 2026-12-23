import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import { setLanguage } from "../i18n";
import { DEFAULT_THEME, setTheme } from "../theme/theme";

// jsdom's screen is 1024 px wide, which is the tablet layout (D81), and it cannot be resized. Tests
// run at the desktop width, where no breakpoint matches; a test of another width stubs its own.
window.matchMedia = (query: string) =>
  ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    dispatchEvent: () => false,
  }) as unknown as MediaQueryList;

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  // Reset the remembered preferences so tests stay independent.
  await setLanguage("en");
  setTheme(DEFAULT_THEME);
  localStorage.clear();
  document.documentElement.removeAttribute("data-theme");
});

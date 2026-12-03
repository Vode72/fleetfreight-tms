import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import en from "../../i18n/en.json";
import fi from "../../i18n/fi.json";
import { setLanguage } from "../../i18n";
import { PHONE_QUERY, TABLET_QUERY } from "../../layout/useMediaQuery";
import { json, mockBackend, USERS, type RecordedCall } from "../../test/mockBackend";
import { renderApp } from "../../test/renderApp";
import { formatMoney, toQuery, EMPTY_FILTERS, type ParkingItem } from "./parkingsApi";

// Leaflet needs a real layout engine; the map gets its own checks in the browser. Here a stub
// shows which areas would be drawn and lets a test click a marker.
vi.mock("./ParkingMap", () => ({
  MAP_START: { lat: 56, lon: 15 },
  ParkingMap: ({
    items,
    onSelect,
  }: {
    items: { id: string; name: string; latitude: string | null }[];
    onSelect: (id: string) => void;
  }) => (
    <div role="region" aria-label="map stub">
      {items
        .filter((i) => i.latitude !== null)
        .map((i) => (
          <button
            key={i.id}
            type="button"
            onClick={() => {
              onSelect(i.id);
            }}
          >
            marker {i.name}
          </button>
        ))}
    </div>
  ),
}));

function parking(n: number, overrides: Partial<ParkingItem> = {}): ParkingItem {
  return {
    id: `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`,
    name: `Demo Truck Parking ${String(n)}`,
    postal_code: null,
    city: "Lübeck",
    country: "DE",
    timezone: "Europe/Berlin",
    latitude: "53.920000",
    longitude: "10.800000",
    has_coordinates: true,
    distance_km: null,
    spaces: 120,
    reefer_plug_count: 20,
    trailer_drop_allowed: true,
    adr_vehicles_allowed: null,
    booking_possible: true,
    booking_required: false,
    services: ["security_staff", "shower"],
    night_price: "25.00",
    price_currency: "EUR",
    checked_from: "2026-12-03",
    checked_until: "2026-12-03",
    certificates: [{ scheme: "eu_sspa", level: "gold" }],
    matched_schemes: [],
    country_risk_level: 3,
    ...overrides,
  };
}

function result(items: ParkingItem[], unknown = 0) {
  return json({ items, total: items.length, limit: 200, offset: 0, unknown_count: unknown });
}

function searches(backend: ReturnType<typeof mockBackend>): URLSearchParams[] {
  return backend.calls
    .filter((c: RecordedCall) => c.method === "GET" && c.path.startsWith("/parkings"))
    .map((c) => new URL(c.path, "http://x").searchParams);
}

function setTablet() {
  vi.stubGlobal("matchMedia", (q: string) => ({
    matches: q === TABLET_QUERY || q === PHONE_QUERY,
    media: q,
    onchange: null,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    addListener: () => undefined,
    removeListener: () => undefined,
    dispatchEvent: () => false,
  }));
}

afterEach(async () => {
  vi.unstubAllGlobals();
  await setLanguage("en");
});

describe("secure parking search", () => {
  it("is in the navigation for viewers and lists the areas on map and list", async () => {
    const backend = mockBackend({ user: USERS.viewer });
    backend.routes["GET /parkings"] = () =>
      result([parking(1), parking(2, { latitude: null, longitude: null, has_coordinates: false })]);
    await renderApp("/", { backend });

    await userEvent.click(screen.getByRole("link", { name: en.nav.items.parkings }));

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(en.parkings.title);
    expect(await screen.findByText("2 parking areas")).toBeInTheDocument();
    // the area without coordinates is only in the list, marked (D101)
    const map = screen.getByRole("region", { name: "map stub" });
    expect(within(map).getAllByRole("button")).toHaveLength(1);
    expect(screen.getByText(en.parkings.locationMissing)).toBeInTheDocument();
    // card values: money as sent, unknown shown as unknown, country risk
    const card = screen.getByRole("button", { name: "Demo Truck Parking 1" }).closest("li");
    if (!card) throw new Error("expected a card");
    expect(card).toHaveTextContent("25.00 EUR");
    expect(card).toHaveTextContent(`${en.parkings.fields.adr}${en.parkings.unknown}`);
    expect(card).toHaveTextContent("3 / 5");
    expect(card).toHaveTextContent("EU SSPA Gold");
    const [first] = searches(backend);
    expect(first?.get("limit")).toBe("200");
    expect(first?.has("eu_sspa_min")).toBe(false);
  });

  it("sends the filters and reports areas left out for missing data", async () => {
    const backend = mockBackend();
    backend.routes["GET /parkings"] = () => result([parking(1)], 2);
    await renderApp("/parkings", { backend });
    await screen.findByText("1 parking area");

    await userEvent.selectOptions(screen.getByLabelText(en.parkings.euSspaMin), "silver");
    await userEvent.selectOptions(screen.getByLabelText(en.parkings.tapaPsrMin), "level_2");
    await userEvent.click(screen.getByLabelText(en.parkings.services.shower));
    await userEvent.click(screen.getByLabelText(en.parkings.flags.adr));
    await userEvent.type(screen.getByLabelText(en.parkings.minReeferPlugs), "5");

    await waitFor(() => {
      const last = searches(backend).at(-1);
      expect(last?.get("min_reefer_plugs")).toBe("5");
    });
    const last = searches(backend).at(-1);
    expect(last?.get("eu_sspa_min")).toBe("silver");
    expect(last?.get("tapa_psr_min")).toBe("level_2");
    expect(last?.getAll("services")).toEqual(["shower"]);
    expect(last?.get("adr")).toBe("true");
    expect(
      await screen.findByText("2 areas left out because the filtered information or, in a distance search, their location is not recorded."),
    ).toBeInTheDocument();
  });

  it("searches around the map centre and clears the distance", async () => {
    const backend = mockBackend();
    backend.routes["GET /parkings"] = () => result([parking(1, { distance_km: "12.3" })]);
    await renderApp("/parkings", { backend });
    await screen.findByText("1 parking area");

    await userEvent.selectOptions(screen.getByLabelText(en.parkings.radius), "50");
    await userEvent.click(screen.getByRole("button", { name: en.parkings.searchAroundCentre }));

    await waitFor(() => {
      expect(searches(backend).at(-1)?.get("radius_km")).toBe("50");
    });
    const last = searches(backend).at(-1);
    expect(last?.get("lat")).toBe("56.0000");
    expect(last?.get("lon")).toBe("15.0000");
    expect(await screen.findByText(/12\.3 km as the crow flies/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: en.parkings.clearPoint }));
    await waitFor(() => {
      expect(searches(backend).at(-1)?.has("lat")).toBe(false);
    });
  });

  it("selecting a marker highlights the card", async () => {
    const backend = mockBackend();
    backend.routes["GET /parkings"] = () => result([parking(1), parking(2)]);
    await renderApp("/parkings", { backend });

    await userEvent.click(await screen.findByRole("button", { name: "marker Demo Truck Parking 2" }));

    expect(screen.getByRole("button", { name: "Demo Truck Parking 2" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Demo Truck Parking 1" })).toHaveAttribute("aria-pressed", "false");
  });

  it("shows an invalid stop and a failed search", async () => {
    const backend = mockBackend();
    backend.routes["GET /parkings"] = () => json({ detail: "bad" }, 422);
    await renderApp("/parkings", { backend });
    expect(await screen.findByText(en.parkings.invalid)).toBeInTheDocument();

    backend.routes["GET /parkings"] = () => json({}, 500);
    await userEvent.selectOptions(screen.getByLabelText(en.parkings.country), "PL");
    expect(await screen.findByText(en.parkings.error)).toBeInTheDocument();
    await waitFor(() => {
      expect(searches(backend).at(-1)?.get("country")).toBe("PL");
    });
  });

  it("uses tabs for map and list on a tablet or phone, in Finnish", async () => {
    setTablet();
    await setLanguage("fi");
    const backend = mockBackend();
    backend.routes["GET /parkings"] = () => result([parking(1)]);
    await renderApp("/parkings", { backend });

    expect(await screen.findByText("1 turvaparkki")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: fi.parkings.tabs.list })).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByRole("region", { name: "map stub" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: fi.parkings.tabs.map }));
    expect(screen.getByRole("region", { name: "map stub" })).toBeInTheDocument();
  });
});

describe("parking search helpers", () => {
  it("leaves empty filters out and needs a start day for an end day", () => {
    expect(toQuery(EMPTY_FILTERS)).toEqual({ limit: 200 });
    expect(toQuery({ ...EMPTY_FILTERS, onUntil: "2026-12-05", minSpaces: "0" })).toEqual({ limit: 200 });
    expect(toQuery({ ...EMPTY_FILTERS, on: "2026-12-03", onUntil: "2026-12-05" })).toMatchObject({
      on: "2026-12-03",
      on_until: "2026-12-05",
    });
  });

  it("formats money from its decimal string without float arithmetic", () => {
    expect(formatMoney("25.00", "EUR", "en")).toBe("25.00 EUR");
    expect(formatMoney("250.00", "SEK", "fi")).toBe("250,00 SEK");
  });
});

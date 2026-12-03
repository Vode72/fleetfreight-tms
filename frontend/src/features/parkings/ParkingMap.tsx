import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";

import { useTheme } from "../../theme/theme";
import type { ParkingItem, SearchPoint } from "./parkingsApi";

/**
 * Tile server (D114): OpenStreetMap by default, replaceable with VITE_MAP_TILE_URL. OSM's tile
 * policy requires the attribution, which stays visible on the map.
 */
const TILE_URL: string =
  (import.meta.env.VITE_MAP_TILE_URL as string | undefined) ?? "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';
/** Northern Europe, where the demo network runs. */
export const MAP_START = { lat: 56, lon: 15 };
const START: L.LatLngExpression = [MAP_START.lat, MAP_START.lon];
const START_ZOOM = 4;

/** A theme colour as the browser resolves it (no hard-coded colours, D9 and D10). */
function token(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** Leaflet puts a string tooltip in as HTML; a text node keeps a place name plain text. */
function textNode(text: string): HTMLElement {
  const span = document.createElement("span");
  span.textContent = text;
  return span;
}

interface ParkingMapProps {
  items: readonly ParkingItem[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  point: SearchPoint | null;
  /** Reports the map centre after every move, for "search around the map centre". */
  onCentreChange: (lat: number, lon: number) => void;
}

/**
 * Leaflet map of the matching parking areas (D30, D114). Areas without coordinates are only in
 * the list (D101). Markers are circles in theme colours; the selected one is enlarged.
 */
export function ParkingMap({ items, selectedId, onSelect, point, onCentreChange }: ParkingMapProps) {
  const { t } = useTranslation();
  // Marker colours come from the theme tokens, so a theme change redraws them.
  const { theme } = useTheme();
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const layer = useRef<L.LayerGroup | null>(null);
  const callbacks = useRef({ onSelect, onCentreChange });

  useEffect(() => {
    callbacks.current = { onSelect, onCentreChange };
  });

  useEffect(() => {
    if (!container.current) return;
    const instance = L.map(container.current, { center: START, zoom: START_ZOOM });
    L.tileLayer(TILE_URL, { attribution: ATTRIBUTION, maxZoom: 18 }).addTo(instance);
    layer.current = L.layerGroup().addTo(instance);
    instance.on("moveend", () => {
      const c = instance.getCenter();
      callbacks.current.onCentreChange(c.lat, c.lng);
    });
    const c = instance.getCenter();
    callbacks.current.onCentreChange(c.lat, c.lng);
    map.current = instance;
    return () => {
      instance.remove();
      map.current = null;
      layer.current = null;
    };
  }, []);

  useEffect(() => {
    const group = layer.current;
    if (!group) return;
    group.clearLayers();
    const accent = token("--accent");
    const selected = token("--severity-orange") || accent;
    if (point) {
      L.circle([Number(point.lat), Number(point.lon)], {
        radius: point.radiusKm * 1000,
        color: accent,
        weight: 1,
        fillOpacity: 0.05,
        interactive: false,
      }).addTo(group);
    }
    for (const item of items) {
      if (item.latitude === null || item.longitude === null) continue;
      const isSelected = item.id === selectedId;
      L.circleMarker([Number(item.latitude), Number(item.longitude)], {
        radius: isSelected ? 10 : 7,
        color: isSelected ? selected : accent,
        weight: 2,
        fillOpacity: 0.7,
      })
        .bindTooltip(textNode(item.name))
        .on("click", () => {
          callbacks.current.onSelect(item.id);
        })
        .addTo(group);
    }
  }, [items, selectedId, point, theme]);

  // A new result set is fitted into view once; moving the map afterwards is the user's choice.
  const fittedFor = useRef("");
  useEffect(() => {
    const instance = map.current;
    const located = items.filter((i) => i.latitude !== null && i.longitude !== null);
    const key = located.map((i) => i.id).join(",");
    if (!instance || !key || key === fittedFor.current) return;
    const bounds = L.latLngBounds(located.map((i) => [Number(i.latitude), Number(i.longitude)]));
    // Fit after layout: the container may get its size only after the map was created (tab
    // switch, late CSS), and Leaflet measures it.
    const frame = requestAnimationFrame(() => {
      fittedFor.current = key;
      instance.invalidateSize();
      instance.fitBounds(bounds, { padding: [24, 24], maxZoom: 9 });
    });
    return () => {
      cancelAnimationFrame(frame);
    };
  }, [items]);

  useEffect(() => {
    const instance = map.current;
    const item = items.find((i) => i.id === selectedId);
    if (!instance || !item || item.latitude === null || item.longitude === null) return;
    instance.panTo([Number(item.latitude), Number(item.longitude)]);
  }, [selectedId, items]);

  return <div ref={container} className="parking-map" role="region" aria-label={t("parkings.map")} />;
}

import { validateStyleMin } from "@maplibre/maplibre-gl-style-spec";
import type { Map as MLMap } from "maplibre-gl";
import { describe, expect, it, vi } from "vitest";
import { baseStyle, mapRequest, watchBasemap } from "./basemap";
import overview from "../../public/maps/regional.geojson?raw";

describe("basemap availability", () => {
  it("validates both styles and defaults to vector tiles", () => {
    expect(validateStyleMin(baseStyle())).toEqual([]);
    expect(validateStyleMin(baseStyle("https://example.org/{z}/{x}/{y}.png"))).toEqual([]);
    expect(baseStyle().sources.detail.type).toBe("vector");
  });

  it("can display the regional map and its labels without third-party requests", () => {
    const style = baseStyle();
    expect(style.sources.regional).toMatchObject({ data: "/maps/regional.geojson" });
    const { features } = JSON.parse(overview) as GeoJSON.FeatureCollection;
    const kinds = new Set(features.map(f => f.properties?.kind));
    expect(kinds).toEqual(new Set(["country", "state", "land", "lakes", "city", "highway"]));
    expect(features.every(f => /^[\x20-\x7e]*$/.test(f.properties?.name ?? ""))).toBe(true);
    expect(mapRequest(style.glyphs!.replace("{range}", "0-255"), "Glyphs").url).toBe("/maps/0-255.pbf");
  });

  it("waits for the viewport, then restores the overview on a later tile error", () => {
    const listeners: Record<string, (event: object) => void> = {};
    const visibility = new Map<string, string>();
    const fallback = vi.fn();
    const style = baseStyle();
    style.layers.push({ id: "route", type: "line", source: "routes" });
    watchBasemap({
      on: (name: string, fn: (event: object) => void) => { listeners[name] = fn; },
      getLayer: (id: string) => style.layers.find(l => l.id === id),
      getStyle: () => style,
      setLayoutProperty: (id: string, _name: string, value: string) => visibility.set(id, value),
    } as unknown as MLMap, fallback);
    const tile = { sourceId: "detail", tile: {}, isSourceLoaded: true };
    listeners.sourcedata({ ...tile, isSourceLoaded: false });
    expect(visibility.size).toBe(0);
    listeners.sourcedata(tile);
    expect(visibility.get("cities")).toBe("none");
    listeners.error({ sourceId: "detail", error: new Error("403") });
    listeners.sourcedata(tile);
    expect(visibility.get("cities")).toBe("visible");
    expect(visibility.get("roads")).toBe("none");
    expect(visibility.has("route")).toBe(false);
    expect(fallback).toHaveBeenCalledOnce();
  });
});

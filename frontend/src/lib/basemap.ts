import type { LayerSpecification, Map as MLMap, StyleSpecification } from "maplibre-gl";

const water = "#bbdfe9";
const land = "#f4f3ec";
const font = "Noto Sans Regular";
const labelPaint = { "text-color": "#354c55", "text-halo-color": "#fff", "text-halo-width": 1.6 };
const regional: LayerSpecification[] = [
  { id: "ocean", type: "background", paint: { "background-color": water } },
  ...(["land", "lakes"] as const).map((kind): LayerSpecification => ({
    id: kind, source: "regional", type: "fill", filter: ["==", "kind", kind],
    paint: { "fill-color": kind === "land" ? land : water },
  })),
  ...(["country", "state", "highway"] as const).map((kind): LayerSpecification => ({
    id: kind, source: "regional", type: "line", filter: ["==", "kind", kind],
    paint: {
      "line-color": { country: "#899c99", state: "#a6b4b2", highway: "#dbbd96" }[kind],
      "line-width": kind === "country" ? 1.5 : 1,
    },
  })),
  {
    id: "cities", source: "regional", type: "symbol",
    filter: ["all", ["==", ["get", "kind"], "city"],
      ["<=", ["get", "rank"], ["step", ["zoom"], 1, 3, 3, 4, 5, 5, 7, 6, 10]]],
    layout: {
      "text-field": ["get", "name"], "text-font": [font], "text-size": 13,
      "symbol-sort-key": ["get", "rank"], "text-padding": 6,
    },
    paint: labelPaint,
  },
];

const vector: LayerSpecification[] = [
  {
    id: "parks", type: "fill", source: "detail", "source-layer": "landcover",
    filter: ["in", "class", "wood", "grass"], paint: { "fill-color": "#dcead9" },
  },
  { id: "water", type: "fill", source: "detail", "source-layer": "water", paint: { "fill-color": water } },
  {
    id: "boundaries", type: "line", source: "detail", "source-layer": "boundary",
    filter: ["all", ["<=", "admin_level", 4], ["!=", "maritime", 1]],
    paint: { "line-color": "#97a7aa", "line-width": ["case", ["==", ["get", "admin_level"], 2], 1.6, 0.8] },
  },
  {
    id: "roads", type: "line", source: "detail", "source-layer": "transportation",
    filter: ["in", "class", "motorway", "trunk", "primary", "secondary", "tertiary", "minor", "service"],
    paint: {
      "line-color": ["match", ["get", "class"], ["motorway", "trunk"], "#dbb07c", "primary", "#dfcba9", "#d1cfc6"],
      "line-width": ["interpolate", ["linear"], ["zoom"], 3, 0.65, 7, 1.2, 14, 3.5],
    },
  },
  {
    id: "places", type: "symbol", source: "detail", "source-layer": "place",
    filter: ["in", "class", "city", "town", "village"],
    layout: {
      "text-field": ["coalesce", ["get", "name:en"], ["get", "name:latin"], ["get", "name"]],
      "text-font": [font], "text-padding": 8, "symbol-sort-key": ["get", "rank"],
      "text-size": ["match", ["get", "class"], "city", 14, 12],
    },
    paint: labelPaint,
  },
];

export function baseStyle(rasterUrl?: string): StyleSpecification {
  return {
    version: 8,
    glyphs: "https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf",
    sources: {
      regional: { type: "geojson", data: "/maps/regional.geojson", attribution: "Natural Earth" },
      detail: rasterUrl ? {
        type: "raster", tiles: [rasterUrl], tileSize: 256,
        attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>',
      } : { type: "vector", url: "https://tiles.openfreemap.org/planet" },
    },
    // The local map covers partial downloads until the detailed viewport is ready.
    layers: [
      { id: "paper", type: "background", paint: { "background-color": land } },
      ...(rasterUrl ? [{ id: "custom", type: "raster" as const, source: "detail" }] : vector),
      ...regional,
    ],
  };
}

export function mapRequest(url: string, type?: string) {
  // All labels in the regional dataset fit in this bundled glyph range.
  return { url: type === "Glyphs" && url.endsWith("/0-255.pbf") ? "/maps/0-255.pbf" : url };
}

export function watchBasemap(map: MLMap, reportFallback: () => void) {
  let detailed = false;
  let failed = false;
  const visibility = (layers: LayerSpecification[], visible: boolean) => {
    for (const layer of layers) {
      if (map.getLayer(layer.id)) map.setLayoutProperty(layer.id, "visibility", visible ? "visible" : "none");
    }
  };
  map.on("sourcedata", (event) => {
    if (failed || detailed || event.sourceId !== "detail" || !event.tile || !event.isSourceLoaded) return;
    detailed = true;
    visibility(regional, false);
  });
  map.on("error", (event) => {
    if (!("sourceId" in event) || event.sourceId !== "detail") {
      console.error(event.error);
      return;
    }
    if (failed) return;
    failed = true;
    // Stop requesting unavailable tiles. Keep all route and weather layers intact.
    visibility(regional, true);
    visibility(map.getStyle().layers.filter(layer => "source" in layer && layer.source === "detail"), false);
    reportFallback();
  });
}

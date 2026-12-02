import { memo, useEffect, useMemo, useRef } from "react";
import maplibregl, { type GeoJSONSource, type Map as MLMap } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import type { Analysis, Checkpoint, HeatMetric, Route } from "../types";
import { RISK_COLOR, RISK_LABEL, describeDrivers, heatColor, heatOpacity } from "../lib/risk";
import { cumulative, riskSegments, truckAt } from "../lib/geo";
import { duration, whenFull } from "../lib/format";

interface Props {
  analysis: Analysis | null;
  selectedId: string | null;
  hour: number;
  metric: HeatMetric;
  heatVisible: boolean;
  focus: { routeId: string; index: number; nonce: number } | null;
  onSelect: (id: string) => void;
}

const STYLE: maplibregl.StyleSpecification = {
  version: 8,
  sources: {
    base: {
      type: "raster",
      tiles: ["a", "b", "c", "d"].map((s) => `https://${s}.basemaps.cartocdn.com/rastertiles/voyager_nolabels/{z}/{x}/{y}@2x.png`),
      tileSize: 256,
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> © <a href="https://carto.com/">CARTO</a>',
    },
    labels: {
      type: "raster",
      tiles: ["a", "b", "c", "d"].map((s) => `https://${s}.basemaps.cartocdn.com/rastertiles/voyager_only_labels/{z}/{x}/{y}@2x.png`),
      tileSize: 256,
    },
  },
  layers: [
    { id: "base", type: "raster", source: "base", paint: { "raster-saturation": -0.55, "raster-contrast": -0.05 } },
  ],
};

const EMPTY: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };
const prefersReducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;

function escapeHtml(s: string) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);
}

function checkpointHtml(route: Route, cp: Checkpoint): string {
  const w = cp.weather;
  const lvl = cp.risk.level;
  const override = cp.risk.load_reason ? `<p class="pop-warn">${escapeHtml(cp.risk.load_reason)}</p>` : "";
  return `
    <div class="pop">
      <div class="pop-head">
        <span class="pop-title">${escapeHtml(route.label)}, mile ${Math.round(cp.mile)}</span>
        <span class="pill" style="background:${RISK_COLOR[lvl]};color:${lvl === 2 ? "#2A2300" : "#fff"}">${RISK_LABEL[lvl]}</span>
      </div>
      <p class="pop-eta">Arrives ${escapeHtml(whenFull(cp.eta_iso))}<br/><span>${duration(cp.elapsed_seconds)} after departure</span></p>
      <dl class="pop-wx">
        <dt>Wind</dt><dd>${w.wind_mph} mph <span>gusts ${w.gust_mph}</span></dd>
        <dt>Rain</dt><dd>${w.rain_in_hr.toFixed(2)} in/hr</dd>
        <dt>Snow</dt><dd>${w.snow_in_hr.toFixed(2)} in/hr</dd>
      </dl>
      <p class="pop-why">${escapeHtml(describeDrivers(cp.risk.drivers))}</p>
      ${override}
    </div>`;
}

function shieldEl(route: Route): HTMLElement {
  const el = document.createElement("button");
  el.type = "button";
  el.className = `map-shield${route.recommended ? " is-rec" : ""}`;
  el.setAttribute("aria-label", `Select ${route.label}`);
  el.innerHTML = `<svg viewBox="0 0 30 32" aria-hidden="true"><path d="M3 4 Q15 0 27 4 Q29 18 15 31 Q1 18 3 4Z"/></svg><span>${route.id}</span>`;
  return el;
}

function pinEl(kind: "origin" | "destination"): HTMLElement {
  const el = document.createElement("div");
  el.className = `map-pin map-pin-${kind}`;
  el.setAttribute("aria-hidden", "true");
  return el;
}

function truckEl(): HTMLElement {
  const el = document.createElement("div");
  el.className = "map-truck";
  el.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 6h11v9H2zM13 9h4.5L21 12.5V15h-8z"/><circle cx="6" cy="17" r="2"/><circle cx="17" cy="17" r="2"/></svg>`;
  return el;
}

function MapViewImpl({ analysis, selectedId, hour, metric, heatVisible, focus, onSelect }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MLMap | null>(null);
  const ready = useRef(false);
  const popup = useRef<maplibregl.Popup | null>(null);
  const markers = useRef<maplibregl.Marker[]>([]);
  const truck = useRef<maplibregl.Marker | null>(null);
  const hoverTip = useRef<HTMLDivElement | null>(null);
  const openCp = useRef<(route: Route, cp: Checkpoint) => void>(() => {});
  const live = useRef({ analysis, selectedId, hour, metric, onSelect });
  live.current = { analysis, selectedId, hour, metric, onSelect };

  const selected = analysis?.routes.find((r) => r.id === selectedId) ?? null;
  const selectedCum = useMemo(
    () => (selected ? cumulative(selected.geometry.coordinates, selected.distance_miles) : null),
    [selected],
  );

  // Heat features carry every hourly frame as properties (risk0..risk48, wind0.. etc.), so
  // scrubbing only swaps a paint expression: no new data, no network, no React re-render of the map.
  const heatData = useMemo<GeoJSON.FeatureCollection>(() => {
    if (!analysis) return EMPTY;
    const h = analysis.heatmap;
    return {
      type: "FeatureCollection",
      features: h.points.map((p, i) => {
        const props: Record<string, number> = { i };
        for (let f = 0; f < h.frames; f++) {
          props[`risk${f}`] = h.risk[i][f];
          props[`wind${f}`] = h.wind_mph[i][f];
          props[`rain${f}`] = h.rain_in_hr[i][f];
          props[`snow${f}`] = h.snow_in_hr[i][f];
        }
        return { type: "Feature", geometry: { type: "Point", coordinates: p }, properties: props };
      }),
    };
  }, [analysis]);

  // 1. Create the map and every layer once.
  useEffect(() => {
    if (!box.current) return;
    const map = new maplibregl.Map({
      container: box.current,
      style: STYLE,
      center: [-98.6, 39.8],
      zoom: 3.6,
      minZoom: 2,
      maxZoom: 14,
      attributionControl: { compact: true },
      dragRotate: false,
      pitchWithRotate: false,
    });
    map.touchZoomRotate.disableRotation();
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    map.addControl(new maplibregl.ScaleControl({ unit: "imperial" }), "bottom-right");
    mapRef.current = map;

    map.on("load", () => {
      map.addSource("heat", { type: "geojson", data: EMPTY });
      map.addSource("routes", { type: "geojson", data: EMPTY });
      map.addSource("segments", { type: "geojson", data: EMPTY });
      map.addSource("checkpoints", { type: "geojson", data: EMPTY });
      map.addSource("rests", { type: "geojson", data: EMPTY });

      map.addLayer({
        id: "heat",
        type: "circle",
        source: "heat",
        paint: { "circle-blur": 1, "circle-radius": 10, "circle-color": RISK_COLOR[1], "circle-opacity": 0 },
      });
      map.addLayer({ id: "labels", type: "raster", source: "labels", paint: { "raster-opacity": 0.85 } });
      map.addLayer({
        id: "routes-casing",
        type: "line",
        source: "routes",
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": "#FFFFFF", "line-width": 7, "line-opacity": 0.9 },
      });
      map.addLayer({
        id: "routes-line",
        type: "line",
        source: "routes",
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": "#5B6670", "line-width": 3.5, "line-opacity": 0.9 },
      });
      map.addLayer({
        id: "routes-hit",
        type: "line",
        source: "routes",
        paint: { "line-color": "#000", "line-width": 18, "line-opacity": 0 },
      });
      map.addLayer({
        id: "segments-casing",
        type: "line",
        source: "segments",
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": "#1F2421", "line-width": 10 },
      });
      map.addLayer({
        id: "segments",
        type: "line",
        source: "segments",
        layout: { "line-cap": "butt", "line-join": "round" },
        paint: {
          "line-width": 6,
          "line-color": ["match", ["get", "level"], 1, RISK_COLOR[1], 2, RISK_COLOR[2], 3, RISK_COLOR[3], 4, RISK_COLOR[4], RISK_COLOR[5]],
        },
      });
      map.addLayer({
        id: "rests",
        type: "circle",
        source: "rests",
        paint: { "circle-radius": 5, "circle-color": "#FFFFFF", "circle-stroke-color": "#1F2421", "circle-stroke-width": 2.5 },
      });
      map.addLayer({
        id: "checkpoints",
        type: "circle",
        source: "checkpoints",
        paint: {
          "circle-color": ["match", ["get", "level"], 1, RISK_COLOR[1], 2, RISK_COLOR[2], 3, RISK_COLOR[3], 4, RISK_COLOR[4], RISK_COLOR[5]],
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, ["case", ["get", "active"], 4, 2.5], 9, ["case", ["get", "active"], 7, 4]],
          "circle-stroke-color": "#FFFFFF",
          "circle-stroke-width": ["case", ["get", "active"], 2, 1],
          "circle-opacity": ["case", ["get", "active"], 1, 0.75],
          "circle-stroke-opacity": ["case", ["get", "active"], 1, 0.75],
        },
      });

      map.on("click", "checkpoints", (e) => {
        const f = e.features?.[0];
        const a = live.current.analysis;
        if (!f || !a) return;
        const route = a.routes.find((r) => r.id === f.properties.route);
        const cp = route?.checkpoints[Number(f.properties.index)];
        if (!route || !cp) return;
        if (route.id !== live.current.selectedId) live.current.onSelect(route.id);
        openPopup(route, cp);
      });
      map.on("click", "routes-hit", (e) => {
        if (map.queryRenderedFeatures(e.point, { layers: ["checkpoints"] }).length) return;
        const id = e.features?.[0]?.properties?.id;
        if (id) live.current.onSelect(String(id));
      });
      for (const layer of ["checkpoints", "routes-hit"]) {
        map.on("mouseenter", layer, () => (map.getCanvas().style.cursor = "pointer"));
        map.on("mouseleave", layer, () => (map.getCanvas().style.cursor = ""));
      }
      map.on("mousemove", "heat", (e) => showHeatTip(e));
      map.on("mouseleave", "heat", () => hoverTip.current && (hoverTip.current.hidden = true));

      ready.current = true;
      map.fire("waycast:ready");
    });

    function openPopup(route: Route, cp: Checkpoint) {
      popup.current?.remove();
      popup.current = new maplibregl.Popup({ offset: 10, maxWidth: "280px", focusAfterOpen: false })
        .setLngLat([cp.lon, cp.lat])
        .setHTML(checkpointHtml(route, cp))
        .addTo(map);
    }
    openCp.current = openPopup;

    function showHeatTip(e: maplibregl.MapLayerMouseEvent) {
      const tip = hoverTip.current;
      const a = live.current.analysis;
      const f = e.features?.[0];
      if (!tip || !a || !f) return;
      if (map.queryRenderedFeatures(e.point, { layers: ["checkpoints", "routes-hit"] }).length) {
        tip.hidden = true;
        return;
      }
      const i = Number(f.properties.i);
      const h = Math.round(live.current.hour);
      const hm = a.heatmap;
      const lvl = hm.risk[i][h] as 1;
      tip.hidden = false;
      tip.style.transform = `translate(${e.point.x + 14}px, ${e.point.y + 14}px)`;
      tip.innerHTML = `<strong style="color:${RISK_COLOR[lvl]}">${RISK_LABEL[lvl]}</strong> for this load<br/>Wind ${hm.wind_mph[i][h]} mph, rain ${hm.rain_in_hr[i][h].toFixed(2)}, snow ${hm.snow_in_hr[i][h].toFixed(2)} in/hr`;
    }

    return () => {
      ready.current = false;
      popup.current?.remove();
      map.remove();
      mapRef.current = null;
    };
  }, []);

  const whenReady = (fn: (m: MLMap) => void) => {
    const m = mapRef.current;
    if (!m) return;
    if (ready.current) fn(m);
    else m.once("waycast:ready" as never, () => fn(m));
  };

  // 2. New analysis: replace data, place markers, frame the trip.
  useEffect(() => {
    whenReady((map) => {
      popup.current?.remove();
      markers.current.forEach((m) => m.remove());
      markers.current = [];
      const src = (id: string) => map.getSource(id) as GeoJSONSource;
      src("heat").setData(heatData);
      if (!analysis) {
        ["routes", "segments", "checkpoints", "rests"].forEach((id) => src(id).setData(EMPTY));
        truck.current?.remove();
        truck.current = null;
        return;
      }

      // Each heat cell is drawn as a blurred disc sized to the grid cell in metres, so the field
      // stays continuous at every zoom level (radius doubles with each zoom step).
      const lat = analysis.heatmap.points.reduce((s, p) => s + p[1], 0) / Math.max(1, analysis.heatmap.points.length);
      const cellM = analysis.heatmap.cell.miles * 1609.344;
      const r0 = (cellM * 1.55) / (78271.517 * Math.cos((lat * Math.PI) / 180));
      map.setPaintProperty("heat", "circle-radius", ["interpolate", ["exponential", 2], ["zoom"], 0, r0, 16, r0 * 2 ** 16]);

      src("routes").setData({
        type: "FeatureCollection",
        features: analysis.routes.map((r) => ({ type: "Feature", geometry: r.geometry, properties: { id: r.id } })),
      });
      for (const r of analysis.routes) {
        const mid = r.checkpoints[Math.floor(r.checkpoints.length / 2)];
        const m = new maplibregl.Marker({ element: shieldEl(r), anchor: "bottom" }).setLngLat([mid.lon, mid.lat]).addTo(map);
        m.getElement().addEventListener("click", (ev) => {
          ev.stopPropagation();
          live.current.onSelect(r.id);
        });
        markers.current.push(m);
      }
      markers.current.push(
        new maplibregl.Marker({ element: pinEl("origin") }).setLngLat([analysis.origin.lon, analysis.origin.lat]).addTo(map),
        new maplibregl.Marker({ element: pinEl("destination") }).setLngLat([analysis.destination.lon, analysis.destination.lat]).addTo(map),
      );
      if (!truck.current) truck.current = new maplibregl.Marker({ element: truckEl() }).setLngLat([analysis.origin.lon, analysis.origin.lat]).addTo(map);

      const b = new maplibregl.LngLatBounds();
      analysis.routes.forEach((r) => r.geometry.coordinates.forEach((c) => b.extend(c)));
      const narrow = map.getContainer().clientWidth < 700;
      map.fitBounds(b, {
        padding: narrow ? { top: 40, bottom: 40, left: 30, right: 30 } : { top: 70, bottom: 210, left: 60, right: 70 },
        duration: prefersReducedMotion() ? 0 : 900,
      });
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [analysis, heatData]);

  // 3. Selection: colour the chosen route by risk, emphasise its checkpoints.
  useEffect(() => {
    whenReady((map) => {
      if (!analysis) return;
      const sel = analysis.routes.find((r) => r.id === selectedId);
      (map.getSource("segments") as GeoJSONSource).setData({ type: "FeatureCollection", features: sel ? riskSegments(sel) : [] });
      (map.getSource("rests") as GeoJSONSource).setData({
        type: "FeatureCollection",
        features: (sel?.rest_stops ?? []).map((s) => ({ type: "Feature", geometry: { type: "Point", coordinates: [s.lon, s.lat] }, properties: { kind: s.kind } })),
      });
      // Selected route last, so its checkpoints draw on top.
      const ordered = [...analysis.routes].sort((a, b) => Number(a.id === selectedId) - Number(b.id === selectedId));
      (map.getSource("checkpoints") as GeoJSONSource).setData({
        type: "FeatureCollection",
        features: ordered.flatMap((r) =>
          r.checkpoints.map((cp) => ({
            type: "Feature" as const,
            geometry: { type: "Point" as const, coordinates: [cp.lon, cp.lat] },
            properties: { route: r.id, index: cp.index, level: cp.risk.level, active: r.id === selectedId },
          })),
        ),
      });
      map.setFilter("routes-line", ["!=", ["get", "id"], selectedId ?? ""]);
      map.setFilter("routes-casing", ["!=", ["get", "id"], selectedId ?? ""]);
      markers.current.forEach((m) => {
        const el = m.getElement();
        if (el.classList.contains("map-shield")) el.classList.toggle("is-selected", el.textContent === selectedId);
      });
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [analysis, selectedId]);

  // 4. Forecast hour / metric: swap paint expressions and move the truck. Runs every animation frame during playback.
  useEffect(() => {
    whenReady((map) => {
      if (!analysis) return;
      const maxF = analysis.heatmap.frames - 1;
      map.setLayoutProperty("heat", "visibility", heatVisible ? "visible" : "none");
      if (heatVisible) {
        map.setPaintProperty("heat", "circle-color", heatColor(metric, hour, maxF));
        map.setPaintProperty("heat", "circle-opacity", heatOpacity(metric, hour, maxF));
      }
      if (selected && truck.current) {
        const t = Date.parse(analysis.heatmap.start_iso) + hour * 3600_000;
        const state = truckAt(selected, (t - Date.parse(selected.departure_iso)) / 1000, selectedCum ?? undefined);
        truck.current.setLngLat(state.position);
        truck.current.getElement().dataset.phase = state.phase;
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [analysis, hour, metric, heatVisible, selected, selectedCum]);

  // 5. Focus a checkpoint picked from the table.
  useEffect(() => {
    if (!focus) return;
    whenReady((map) => {
      const route = live.current.analysis?.routes.find((r) => r.id === focus.routeId);
      const cp = route?.checkpoints[focus.index];
      if (!route || !cp) return;
      map.easeTo({ center: [cp.lon, cp.lat], zoom: Math.max(map.getZoom(), 7), duration: prefersReducedMotion() ? 0 : 600 });
      openCp.current(route, cp);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focus]);

  return (
    <div className="map-wrap">
      <div ref={box} className="map" role="region" aria-label="Route map" />
      <div ref={hoverTip} className="heat-tip" hidden />
    </div>
  );
}

export const MapView = memo(MapViewImpl);

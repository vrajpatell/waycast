import type { Checkpoint, Route } from "../types";

type LonLat = [number, number];
const R_MI = 3958.7613;
const rad = (d: number) => (d * Math.PI) / 180;

export function haversineMi(a: LonLat, b: LonLat): number {
  const dp = rad(b[1] - a[1]);
  const dl = rad(b[0] - a[0]);
  const h = Math.sin(dp / 2) ** 2 + Math.cos(rad(a[1])) * Math.cos(rad(b[1])) * Math.sin(dl / 2) ** 2;
  return 2 * R_MI * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** Cumulative miles at each vertex, scaled so the last value equals `totalMiles` (the router's road distance). */
export function cumulative(coords: LonLat[], totalMiles?: number): number[] {
  const cum = [0];
  for (let i = 1; i < coords.length; i++) cum.push(cum[i - 1] + haversineMi(coords[i - 1], coords[i]));
  const last = cum[cum.length - 1];
  if (totalMiles && last > 0) {
    const k = totalMiles / last;
    for (let i = 0; i < cum.length; i++) cum[i] *= k;
  }
  return cum;
}

function upperIndex(arr: number[], x: number): number {
  let lo = 0;
  let hi = arr.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (arr[mid] <= x) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

export function pointAtMile(coords: LonLat[], cum: number[], mile: number): LonLat {
  if (mile <= 0) return coords[0];
  if (mile >= cum[cum.length - 1]) return coords[coords.length - 1];
  const j = upperIndex(cum, mile);
  const i = j - 1;
  const span = cum[j] - cum[i];
  const f = span > 0 ? (mile - cum[i]) / span : 0;
  return [coords[i][0] + (coords[j][0] - coords[i][0]) * f, coords[i][1] + (coords[j][1] - coords[i][1]) * f];
}

/** Vertices of the line between two mileposts (inclusive, interpolated ends). */
export function sliceByMiles(coords: LonLat[], cum: number[], from: number, to: number): LonLat[] {
  const a = Math.max(0, from);
  const b = Math.min(cum[cum.length - 1], to);
  if (b <= a) return [];
  const out: LonLat[] = [pointAtMile(coords, cum, a)];
  for (let i = upperIndex(cum, a); i < coords.length && cum[i] < b; i++) out.push(coords[i]);
  out.push(pointAtMile(coords, cum, b));
  return out;
}

/** The stretch of road each checkpoint represents: midpoint-to-midpoint with its neighbours. */
export function checkpointSpans(cps: Checkpoint[], total: number): [number, number][] {
  return cps.map((cp, i) => [
    i === 0 ? 0 : (cps[i - 1].mile + cp.mile) / 2,
    i === cps.length - 1 ? total : (cp.mile + cps[i + 1].mile) / 2,
  ]);
}

/** Risk-coloured pieces of a route, one per checkpoint span. */
export function riskSegments(route: Route): GeoJSON.Feature<GeoJSON.LineString>[] {
  const coords = route.geometry.coordinates;
  const cum = route.vertex_miles ?? cumulative(coords, route.distance_miles);
  return checkpointSpans(route.checkpoints, route.distance_miles)
    .map(([a, b], i) => ({
      type: "Feature" as const,
      geometry: { type: "LineString" as const, coordinates: sliceByMiles(coords, cum, a, b) },
      properties: { level: route.checkpoints[i].risk.level, index: i },
    }))
    .filter((f) => f.geometry.coordinates.length >= 2);
}

export interface TruckState {
  mile: number;
  position: LonLat;
  phase: "waiting" | "driving" | "break" | "off_duty" | "arrived";
  nearest: Checkpoint;
}

// Routes are immutable for the lifetime of a comparison. Reuse the sorted time
// profile across the scrubber and map instead of rebuilding it for every frame.
const profiles = new WeakMap<Route, { t: number; mile: number }[]>();

function profile(route: Route) {
  const cached = profiles.get(route);
  if (cached) return cached;
  const dep = Date.parse(route.departure_iso);
  const knots: { t: number; mile: number }[] = route.checkpoints.map((cp) => ({ t: cp.elapsed_seconds, mile: cp.mile }));

  for (const s of route.rest_stops) {
    const t0 = (Date.parse(s.start_iso) - dep) / 1000;
    const t1 = (Date.parse(s.end_iso) - dep) / 1000;
    knots.push({ t: t0, mile: s.mile }, { t: t1, mile: s.mile });

  }
  knots.sort((a, b) => a.t - b.t || a.mile - b.mile);

  profiles.set(route, knots);
  return knots;
}

/**
 * Where the truck is `elapsedS` seconds after departure. Uses the checkpoints'
 * wall-clock ETAs (which already include rest) plus each rest stop's
 * stationary interval, so the marker parks during breaks instead of creeping.
 */
export function truckAt(route: Route, elapsedS: number, cum?: number[]): TruckState {
  const coords = route.geometry.coordinates;
  const c = cum ?? route.vertex_miles ?? cumulative(coords, route.distance_miles);
  const knots = profile(route);
  const now = Date.parse(route.departure_iso) + elapsedS * 1000;
  const rest = route.rest_stops.find(s => now >= Date.parse(s.start_iso) && now < Date.parse(s.end_iso));
  let phase: TruckState["phase"] = rest?.kind ?? "driving";
  let mile: number;
  if (elapsedS <= 0) {
    mile = 0;
    phase = elapsedS < 0 ? "waiting" : "driving";
  } else if (elapsedS >= knots[knots.length - 1].t) {
    mile = route.distance_miles;
    phase = "arrived";
  } else {
    let j = 1;
    while (j < knots.length && knots[j].t <= elapsedS) j++;
    const a = knots[j - 1];
    const b = knots[j];
    const f = b.t > a.t ? (elapsedS - a.t) / (b.t - a.t) : 0;
    mile = a.mile + (b.mile - a.mile) * f;
  }
  let nearest = route.checkpoints[0];
  for (const cp of route.checkpoints) if (Math.abs(cp.mile - mile) < Math.abs(nearest.mile - mile)) nearest = cp;
  return { mile, position: pointAtMile(coords, c, mile), phase, nearest };
}

import { describe, expect, it } from "vitest";
import type { Checkpoint, Route } from "../types";
import { checkpointSpans, cumulative, pointAtMile, riskSegments, sliceByMiles, truckAt } from "./geo";

const line: [number, number][] = [
  [-100, 40],
  [-100, 41],
  [-100, 42],
];

function cp(index: number, mile: number, elapsed: number, level = 1): Checkpoint {
  return {
    index,
    mile,
    lat: 40,
    lon: -100,
    drive_seconds: elapsed,
    elapsed_seconds: elapsed,
    eta_iso: new Date(Date.UTC(2026, 11, 3, 8) + elapsed * 1000).toISOString(),
    segment_miles: 0,
    weather: { wind_mph: 0, gust_mph: 0, rain_in_hr: 0, snow_in_hr: 0, forecast_hour_iso: "" },
    risk: { level: level as 1, label: "", factors: { wind: 1, rain: 1, snow: 1 }, drivers: [], load_override: false, load_reason: null },
  };
}

const route: Route = {
  id: "A",
  label: "Route A",
  rank: 1,
  recommended: true,
  provider: "test",
  via_detour: false,
  distance_miles: 100,
  drive_seconds: 7200,
  rest_seconds: 1800,
  trip_seconds: 9000,
  car_duration_seconds: 7000,
  departure_iso: "2026-12-03T08:00:00Z",
  arrival_iso: "2026-12-03T10:30:00Z",
  geometry: { type: "LineString", coordinates: line },
  checkpoints: [cp(0, 0, 0), cp(1, 50, 3600, 4), cp(2, 100, 9000)],
  rest_stops: [
    { kind: "break", mile: 50, lat: 41, lon: -100, start_iso: "2026-12-03T09:00:00Z", end_iso: "2026-12-03T09:30:00Z", duration_seconds: 1800 },
  ],
  summary: {} as Route["summary"],
};

describe("geometry", () => {
  it("scales cumulative distance to the road distance", () => {
    const c = cumulative(line, 100);
    expect(c[2]).toBeCloseTo(100);
    expect(c[1]).toBeCloseTo(50, 0);
  });

  it("interpolates and slices by milepost", () => {
    const c = cumulative(line, 100);
    expect(pointAtMile(line, c, 25)[1]).toBeCloseTo(40.5, 2);
    const s = sliceByMiles(line, c, 25, 75);
    expect(s.length).toBe(3);
    expect(s[0][1]).toBeCloseTo(40.5, 2);
    expect(s[2][1]).toBeCloseTo(41.5, 2);
  });

  it("splits a route into midpoint spans that cover it exactly", () => {
    expect(checkpointSpans(route.checkpoints, 100)).toEqual([
      [0, 25],
      [25, 75],
      [75, 100],
    ]);
    const segs = riskSegments(route);
    expect(segs.map((f) => f.properties?.level)).toEqual([1, 4, 1]);
  });
});

describe("truck position", () => {
  it("drives, parks during a break, then continues", () => {
    expect(truckAt(route, -600).phase).toBe("waiting");
    expect(truckAt(route, 1800).mile).toBeCloseTo(25);
    const parked = truckAt(route, 4500);
    expect(parked.phase).toBe("break");
    expect(parked.mile).toBeCloseTo(50);
    expect(truckAt(route, 5400 + 1800).mile).toBeCloseTo(75);
    expect(truckAt(route, 99999).phase).toBe("arrived");
  });
});

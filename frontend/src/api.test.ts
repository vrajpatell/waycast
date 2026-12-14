import { afterEach, expect, it, vi } from "vitest";
import { analyze } from "./api";
import type { AnalyzeRequest } from "./types";

const trip: AnalyzeRequest = {
  origin: "Denver, CO", destination: "Salt Lake City, UT", load_weight_lb: 42000,
  interval_miles: 25, departure: "2026-12-14T18:30:00Z", hos_enabled: true,
};

const plan = (latitude: string) => Response.json({ forecast_queries: [{ latitude, longitude: "-105" }] });

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("retries a busy forecast once, scores the result and reuses the forecast for load edits", async () => {
  vi.useFakeTimers();
  const result = { routes: [{ id: "A" }] };
  const record = { latitude: 40, longitude: -105 };
  const fetch = vi.fn()
    .mockResolvedValueOnce(plan("40"))
    .mockResolvedValueOnce(new Response(null, { status: 503 }))
    .mockResolvedValueOnce(Response.json(record))
    .mockResolvedValueOnce(Response.json(result))
    .mockResolvedValueOnce(plan("40"))
    .mockResolvedValueOnce(Response.json(result));
  vi.stubGlobal("fetch", fetch);
  const comparison = analyze(trip);
  await vi.runAllTimersAsync();
  expect(await comparison).toEqual(result);
  expect(await analyze({ ...trip, load_weight_lb: 30000 })).toEqual(result);
  expect(fetch).toHaveBeenCalledTimes(6);
  expect(JSON.parse(fetch.mock.calls[5][1].body).records).toEqual([record]);
});

it("honours provider rate limits without retrying or substituting the demo", async () => {
  const fetch = vi.fn().mockResolvedValueOnce(plan("41")).mockResolvedValueOnce(new Response(null, { status: 429 }));
  vi.stubGlobal("fetch", fetch);
  await expect(analyze(trip)).rejects.toThrow("rate-limited");
  expect(fetch).toHaveBeenCalledTimes(2);
});

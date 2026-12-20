import type { Analysis, AnalyzeRequest } from "./types";

const BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");
type Query = Record<string, string>;
interface ForecastPlan { forecast_queries: Query[] }

export class ApiError extends Error {}

async function request(url: string, options: RequestInit, service: string) {
  let res = await fetch(url, options);
  // A busy forecast provider sometimes returns a transient 503. Retry only
  // idempotent reads, never quota responses or the analysis POST.
  if (options.method === "GET" && [502, 503, 504].includes(res.status)) {
    await new Promise(resolve => setTimeout(resolve, 1500));
    options.signal?.throwIfAborted();
    res = await fetch(url, options);
  }
  const data = await res.json().catch(() => null);
  if (!res.ok || !data) {
    if (typeof data?.error === "string") throw new ApiError(data.error);
    if (res.status === 429) throw new ApiError(`${service} is rate-limited. Try later or use the simulated storm demo.`);
    if (res.status >= 500) throw new ApiError(`${service} is temporarily unavailable. Try later or use the simulated storm demo.`);
    throw new ApiError(`${service} could not complete the request (${res.status}).`);
  }
  return data;
}

// Short-lived in-memory cache scoped to this tab. Share forecast locations across
// weight, rest and interval edits without accepting client observations into Django's cache.
const recent = new Map<string, { expires: number; record: unknown }>();

async function fetchWeather(queries: Query[], signal?: AbortSignal) {
  const records: unknown[] = [];
  for (const query of queries) {
    const { latitude, longitude, ...window } = query;
    const lats = latitude.split(",");
    const lons = longitude.split(",");
    const keys = lats.map((lat, i) => JSON.stringify([lat, lons[i], window]));
    const hits = keys.map(key => recent.get(key));
    const missing = hits.map((_, i) => i).filter(i => (hits[i]?.expires ?? 0) <= Date.now());
    if (missing.length) {
      const params = new URLSearchParams({
        ...window,
        latitude: missing.map(i => lats[i]).join(","),
        longitude: missing.map(i => lons[i]).join(","),
      });
      const data = await request(`https://api.open-meteo.com/v1/forecast?${params}`, { signal, method: "GET" }, "Open-Meteo");
      const rows = Array.isArray(data) ? data : [data];
      if (rows.length !== missing.length) throw new ApiError("Open-Meteo returned an incomplete forecast.");
      missing.forEach((i, j) => {
        const entry = { expires: Date.now() + 600_000, record: rows[j] };
        hits[i] = entry;
        recent.set(keys[i], entry);
      });
      while (recent.size > 1000) recent.delete(recent.keys().next().value!);
    }
    records.push(...hits.map(hit => hit!.record));
  }
  return records;
}

export async function analyze(req: AnalyzeRequest, signal?: AbortSignal): Promise<Analysis> {
  const post = (records?: unknown[]): Promise<Analysis | ForecastPlan> => request(`${BASE}/api/analyze/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...req, browser_weather: !req.demo, records }),
    signal,
  }, "Waycast");
  try {
    const plan = await post();
    if (!("forecast_queries" in plan)) return plan;
    const result = await post(await fetchWeather(plan.forecast_queries, signal));
    if ("forecast_queries" in result) throw new ApiError("Trip details changed. Please compare again.");
    return result;
  } catch (e) {
    if ((e as Error).name === "AbortError" || e instanceof ApiError) throw e;
    throw new ApiError("Could not reach Waycast or Open-Meteo. Check your connection or try the simulated storm demo.");
  }
}

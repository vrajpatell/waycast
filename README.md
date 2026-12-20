# Waycast: weather-aware truck routing

**[Open the hosted app](https://waycast.onrender.com/) · [Walkthrough guide](docs/WALKTHROUGH.md)**

Use **Compare routes** for live data. **Storm demo · simulated** runs a reproducible Denver–Salt Lake City example with saved OSRM routes and hypothetical weather. It respects the selected load, spacing and rest setting. The public service may take a moment to wake up.

Waycast helps a truck driver choose the safest route for the weather ahead. Enter an origin, a destination, a departure time and the load weight. Waycast then:

1. seeks **three distinct routes** using a routing API,
2. places **checkpoints every 10, 25 or 50 miles** and works out when the truck reaches each one, using real per-segment road speeds, a truck speed cap and mandatory Hours-of-Service rest stops,
3. reads the **forecast for that place at that hour** (wind, rain, snow),
4. classifies each checkpoint with the brief's **risk table and load-weight rules**,
5. **recommends** the route with the fewest No Travel, Severe and High miles, then the lowest average risk, then the shortest travel time, and explains why,
6. shows everything on a map: the three routes, risk-coloured checkpoints with ETAs and weather, route summaries, and a **weather heatmap over the corridor with a 0–48 hour slider** that plays smoothly and moves a truck marker along the selected route.

Stack: **Django 5 + Django REST Framework** (API), **React 18 + TypeScript + Vite + MapLibre GL** (UI), **OSRM or OpenRouteService** (routing), **Nominatim** (geocoding), **Open-Meteo** (forecasts). No API keys are needed to run it.

---

## Contents

- [Quick start](#quick-start)
- [How it works](#how-it-works)
- [Risk rules as implemented](#risk-rules-as-implemented)
- [Route recommendation](#route-recommendation)
- [ETAs: why they are not distance ÷ average speed](#etas-why-they-are-not-distance--average-speed)
- [Weather sampling](#weather-sampling)
- [Map and heatmap](#map-and-heatmap)
- [API](#api)
- [Project layout](#project-layout)
- [Testing](#testing)
- [Deployment](#deployment)
- [Configuration](#configuration)
- [Limitations and next steps](#limitations-and-next-steps)

More detail: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) (design decisions) and [`docs/WALKTHROUGH.md`](docs/WALKTHROUGH.md) (Loom script).

---

## Quick start

Requirements: Python 3.12+, Node 20+.

```bash
# 1. API
cd backend
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env
python manage.py runserver 8000

# 2. UI (second terminal)
cd frontend
npm install
npm run dev            # http://localhost:5173  (proxies /api to :8000)
```

Click **Compare routes**, or use a sample trip. When the routing API provides fewer than three suitable options after detours, Waycast reports the shortfall and compares only those returned.

Run everything in one container, the way it is deployed:

```bash
docker build -t waycast .
docker run -p 8000:8000 -e DJANGO_SECRET_KEY=dev -e DJANGO_ALLOWED_HOSTS='*' waycast
# http://localhost:8000
```

---

## How it works

```
POST /api/analyze/
  │
  ├─ geocode origin + destination ............ Nominatim (cached 24 h); "lat, lon" also accepted
  ├─ three_routes() .......................... OSRM alternatives (or ORS driving-hgv)
  │     └─ if < 3 distinct: detour waypoints either side of the O–D line, fetched in parallel,
  │        filtered for length, loops/spikes and overlap (< 80 % shared)
  ├─ build_timeline() per route .............. per-segment durations, 65 mph truck cap,
  │                                            time-aware geometry simplification
  ├─ sample_checkpoints() .................... every 10/25/50 mi, ETA = departure + drive + HOS rest
  ├─ build_corridor_grid() ................... regular grid within 30 mi of any route (≤ 100 cells in Docker)
  ├─ weather.fetch_series() .................. ONE batched Open-Meteo call set for checkpoints + grid,
  │                                            only the hours needed, units verified, cached 20 min
  ├─ assess() at each checkpoint's ETA ....... risk table + load rules
  ├─ summarize() + rank_routes() ............. mile-weighted totals, lexicographic ranking, explanation
  └─ heatmap ................................. 49 hourly frames (exact departure + 0…48 h) × grid cells
```

For the Denver–Salt Lake City example, the truck router tries intermediate road points on I-80, I-70 and US-40 among its eight candidate detours. Each route is calculated live by the truck API and must pass the same overlap, distance and loop checks. No storm simulation data enters the live comparison.

The diagram shows the server API. The hosted UI requests a plan with `browser_weather: true` and loads public Open-Meteo forecasts directly from the browser. This shares rounded weather locations and timestamps with the provider. Django then validates the returned records and computes the scores. Each tab retains forecasts for ten minutes. Changing the load can reuse these points. There are no weather requests during playback. With a custom weather endpoint or paid key, the entire fetch stays server-side and credentials stay private.

A typical cross-state request (3 routes × ~400 mi, 25-mile checkpoints, ~90 grid cells) makes 1 routing call (plus up to 8 parallel detour calls when needed), 2 geocoding calls and about 2 parallel weather calls. Identical server-only requests are served from cache for 10 minutes.

---

## Risk rules as implemented

All thresholds live in one module, [`backend/routing/domain/risk.py`](backend/routing/domain/risk.py), and are served to the UI from `GET /api/rules/` so the legend and heatmap colours can't drift from the backend.

| Condition | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind (sustained, mph) | < 25 | 25 – < 35 | 35 – < 45 | 45 – < 55 | ≥ 55 |
| Rain (in/hr) | < 0.10 | 0.10 – < 0.25 | 0.25 – < 0.50 | 0.50 – 1.00 | > 1.00 |
| Snow (in/hr) | < 0.5 | 0.5 – < 1.0 | 1.0 – < 2.0 | 2.0 – 3.0 | > 3.0 |

**Shared boundaries.** The brief's ranges share end points ("0.10–0.25", "0.25–0.50"). Waycast resolves every shared point the way the brief resolves the ones it spells out ("< 25 mph" is Low, so 25 mph is Moderate): **a value on a boundary takes the higher tier**. That is also the cautious choice for a safety tool. The only exceptions are the two limits the brief writes with a strict ">" (rain > 1.00, snow > 3.0). Wind is treated as continuous, so 34.6 mph is Moderate, not unclassified.

**A checkpoint's weather tier** is the worst of its wind, rain and snow tiers.

**Load rules** are applied on top and can only raise the tier:

| Wind | Load | Result |
|---|---|---|
| ≥ 55 mph | any | No Travel |
| 45 – < 55 mph | > 30,000 lb | No Travel |
| 35 – < 45 mph | > 40,000 lb | Severe |

Each checkpoint records which factor set its tier (`drivers`: wind, rain, snow or "wind+load") and the load rule's reason, and the UI shows both.

---

## Route recommendation

Routes are sorted lexicographically by:

1. fewest **No Travel** miles (added ahead of Severe because it is strictly worse),
2. fewest **Severe** miles,
3. fewest **High** miles,
4. lowest **mile-weighted average risk** (Low = 1 … No Travel = 5),
5. shortest **total trip time** (driving plus required rest).

"Miles" at a tier come from each checkpoint's `segment_miles`, the road between the midpoints to its neighbours. These spans add up to exactly the route length, so a 25-mile checkpoint at Severe contributes 25 Severe miles.

A route with any No Travel exposure is ineligible for recommendation. If all routes are blocked, the API returns `route_id: null` and all `recommended` flags are false. The UI still lets you inspect the ranked routes. Sub-mile exposure and small differences in weighted risk count before time breaks a tie.

The response explains the choice against each alternative and names the deciding criterion and the time trade-off, for example *"Route B has 30 fewer Severe miles than Route A, at the cost of 1 h 30 min more travel time."* If every route has No Travel miles, the recommendation becomes **Delay departure**, and the scrubber shows how conditions change. **Compare later departures** re-scores each checkpoint for delays of 3, 6, 12 and 24 hours using the same roads and drive times. Only delays with complete data for every route within the allowed departure window are shown.

---

## ETAs: why they are not distance ÷ average speed

Checkpoint ETAs decide which forecast hour is read, so they need to be right:

- **Real speed profile.** OSRM is asked for `annotations=duration` (ORS step durations are spread over their vertices). Cumulative time is kept at every vertex, so a slow city start followed by open interstate is reflected.
- **Truck speed cap.** Car-profile segment speeds above `TRUCK_SPEED_CAP_MPH` (default 65) are slowed to it.
- **Hours of Service** (FMCSA, property-carrying; on by default, can be switched off in the form): a 30-minute break before driving beyond 8 cumulative hours, and 10 hours off duty after 11 hours of driving. A 900-mile trip therefore arrives the next day, and its later checkpoints read the forecast for when the truck actually gets there. Rest stops appear on the map, in the checkpoint table and on the timeline.
- **Geometry simplification** keeps any vertex whose removal would shift interpolated time by more than 30 seconds, so shrinking the payload doesn't flatten the speed profile.

---

## Weather sampling

Open-Meteo's hourly variables come in two kinds, and Waycast reads them differently:

| Variable | Meaning | How it's read at an ETA |
|---|---|---|
| `wind_speed_10m` | instantaneous at HH:00 | linear interpolation between the two surrounding hours |
| `rain` + `showers` | total over the **preceding** hour | the slot ending after the ETA (13:20 reads 14:00, which covers 13:00–14:00) |
| `snowfall` | total over the preceding hour | same as rain |
| `wind_gusts_10m` | maximum over the preceding hour | same; shown for context, not used for risk |

An hourly total is the rate in inches per hour, which is the unit the risk table uses. Rain is `rain + showers`, so convective downpours count.

**Units are verified, not assumed.** Waycast reads `hourly_units` from every response and converts mph/km/h/m/s/knots and inch/mm/cm explicitly. (With `precipitation_unit=inch`, Open-Meteo already returns snowfall in inches; converting it from centimetres again would under-report snow by 2.54×.)

Only the hours needed are requested (`start_hour`/`end_hour`): from the departure hour to whichever is later, the last checkpoint ETA or the end of the 48-hour heatmap. Points are snapped to about 0.7 mi and de-duplicated across routes before fetching.

An incomplete wind, rain, shower or snow observation at a checkpoint stops the comparison. A missing gust is optional. Missing corridor cells appear grey and have null values in the API.

Departures are accepted from a few hours ago up to 7 days ahead, so the whole trip and the 48-hour heatmap stay inside Open-Meteo's 16-day forecast.

---

## Map and heatmap

- **Map summaries** show each route’s distance, duration and worst tier, plus the selected arrival time. **Worst point** opens the highest-risk checkpoint. **Fit routes** restores the overview.
- **All returned routes** are drawn. The selected one is coloured by risk, segment by segment; the others are grey and clickable. Route letters sit on interstate-style shields; the recommended one is blue.
- **Checkpoints** are risk-coloured dots on every route. Clicking one, or a row in the table, opens a popup with the ETA, time since departure, wind and gusts, rain, snow, the risk tier, which factor caused it, and any load-rule escalation.
- **Route cards** show distance, total trip time (driving and rest in the tooltip), arrival time, the worst tier, No Travel/Severe/High miles, average risk, and a risk ribbon by distance.
- **Heatmap.** MapLibre's built-in heatmap layer shows point *density*, not values, so a busy area would look riskier simply because more points are packed there. Waycast instead puts forecasts on a **regular grid** along the corridor and draws each cell as a blurred disc sized to the cell in metres. The colour at any spot is that cell's actual value, and it stays continuous at every zoom level. Layers: **Risk** (includes the load rules), **Wind**, **Rain**, **Snow**. Every colour stop sits on a threshold from the risk table, so a colour means the same tier on every layer. Hovering a cell shows its values.
- **0–48 h slider.** All 49 hourly frames for every metric arrive in the first response and are stored as feature properties. Moving the slider swaps one paint expression, with no network calls and no new data. Playback uses `requestAnimationFrame` for continuous truck motion. The corridor shows the nearest hourly snapshot, labeled separately from the truck time. Road colours always represent checkpoint ETAs. The API supplies strict and inclusive colour boundaries.
- **Truck marker and route timeline.** The slider moves a truck along the selected route. It stops during breaks, and the panel shows where the truck is and what it's doing. Under the slider, the selected route's risk is drawn on the same time axis, with rest stops hatched and arrival marked, so you can see whether the truck reaches a storm before or after it passes.
- Map layers are created once. Selecting a route or moving the slider only updates data or paint properties, so nothing is torn down or rebuilt.

---

## API

### `POST /api/analyze/`

```json
{
  "origin": "Denver, CO",
  "destination": "Salt Lake City, UT",
  "departure": "2026-12-03T14:00:00Z",
  "load_weight_lb": 42000,
  "interval_miles": 25,
  "hos_enabled": true,
  "demo": false
}
```

`origin`/`destination` accept a place name or `"lat, lon"`. `interval_miles` ∈ {10, 25, 50}. `load_weight_lb` 0–120,000.

The default API mode fetches weather server-side and may return 503 if the provider throttles the server. For the browser flow, set `browser_weather: true`. A `forecast_queries` response contains parameters for the public forecast endpoint. Send the same request with `records` containing the concatenated location responses in order. The server verifies location proximity, units, UTC timestamps, count and coverage. These records are client-supplied and cannot be authenticated as provider-issued. Scores calculated from them never enter shared caches. Use the server-only path with a dedicated quota for trusted integrations.

Response (abridged):

```jsonc
{
  "routes": [{
    "id": "B", "label": "Route B", "rank": 1, "recommended": true,
    "distance_miles": 397.9, "drive_seconds": 23880, "rest_seconds": 0, "trip_seconds": 23880,
    "departure_iso": "...Z", "arrival_iso": "...Z",
    "geometry": { "type": "LineString", "coordinates": [[lon, lat], ...] },
    "checkpoints": [{
      "index": 3, "mile": 75.0, "lat": 40.1, "lon": -106.2, "eta_iso": "...Z",
      "elapsed_seconds": 4520, "segment_miles": 25.0,
      "weather": { "wind_mph": 38.2, "gust_mph": 51.0, "rain_in_hr": 0.02, "snow_in_hr": 0.6, "forecast_hour_iso": "...Z" },
      "risk": { "level": 4, "label": "Severe", "factors": {"wind": 3, "rain": 1, "snow": 2},
                "drivers": ["wind+load"], "load_override": true,
                "load_reason": "Wind 38 mph with a 42,000 lb load (> 40,000 lb) is Severe" }
    }],
    "rest_stops": [{ "kind": "break", "mile": 512.3, "start_iso": "...", "end_iso": "...", "lat": 0, "lon": 0 }],
    "summary": { "no_travel_miles": 0, "severe_miles": 25, "high_miles": 50, "moderate_miles": 0,
                 "low_miles": 322.9, "avg_risk": 1.44, "max_risk": 4, "max_risk_label": "Severe" }
  }],
  "recommendation": { "route_id": "B", "status": "caution", "headline": "...", "reasons": ["..."] },
  "heatmap": { "start_iso": "...", "frames": 49, "cell": { "miles": 15.1 },
               "points": [[lon, lat]], "risk": [[1, 1, 2, ...]], "wind_mph": [[...]], "rain_in_hr": [[...]], "snow_in_hr": [[...]] },
  "rules": { ... }, "meta": { "timings_ms": { ... } }
}
```

Errors always look like `{"error": "human-readable message"}`: **400** for invalid input, **422** for a place that can't be found or a departure out of range, **502** when an upstream service fails, **503** when it is rate-limiting.

### `GET /api/rules/` returns the risk thresholds and load rules. `GET /api/health/` returns `{"status":"ok"}`.

---

## Project layout

```
backend/
  config/                 Django settings (all env-driven), URLs, WSGI
  routing/
    domain/               pure logic, no I/O
      risk.py             risk table, load rules, assessment
      hos.py              Hours-of-Service drive time -> wall-clock time
      timeline.py         truck timeline, checkpoints + ETAs, rest-stop positions
      forecast.py         hourly series + ETA lookup (instantaneous vs. accumulated)
      ranking.py          summaries, ranking, explanations
      corridor.py         regular heatmap grid around the routes
      geo.py              haversine, interpolation, time-aware simplification, spatial hash
    providers/            external APIs (each returns domain types)
      http.py             pooled client, retries with backoff, UpstreamError
      geocoding.py        Nominatim
      routing.py          OSRM, OpenRouteService, three-distinct-routes strategy
      weather.py          Open-Meteo batching, unit verification, caching
    services/analysis.py  orchestration
    views.py, serializers.py, urls.py
    tests/                pytest: domain, providers and full API with deterministic fakes
frontend/
  src/
    App.tsx               state + layout
    api.ts, types.ts
    lib/                  risk colours/expressions, geometry (truck position, segments), formatting
    components/           TripForm, Recommendation, RouteList, CheckpointTable, MapView, ForecastScrubber
Dockerfile, render.yaml   single-service deploy (Django serves the built SPA)
```

---

## Testing

```bash
cd backend && pytest          # domain, providers and API
cd frontend && npm test       # geometry, truck position and map expressions
cd frontend && npm run build  # strict TypeScript + production build
```

The backend suite covers every threshold boundary for wind, rain and snow, each load rule at and around its limits (including "load rules never lower risk"), HOS timing and the rest-stop schedule, ETAs following a non-uniform speed profile, checkpoint placement for every interval, mile-weighted summaries, ranking order and tie-breaks, explanation text, unit conversion (including the double-conversion trap), ETA-to-forecast-hour lookup, the three-route strategy (detours, duplicates, over-long detours, spike detection), corridor grid bounds, and the full API contract, validation and error mapping, with deterministic fakes for every external service. CI (`.github/workflows/ci.yml`) runs lint, tests and the production build.

---

## Deployment

**Render (one service, recommended).** Push to GitHub, then in Render choose *New → Blueprint* and select the repo. `render.yaml` builds the Dockerfile: Node builds the UI, and Django serves both the API and the static app with WhiteNoise and Gunicorn. Health check: `/api/health/`.

**Any Docker host** (Fly.io, Railway, Cloud Run): build the root `Dockerfile` and set `DJANGO_SECRET_KEY` and `DJANGO_ALLOWED_HOSTS`. The container listens on `$PORT`.

**Split hosting** (UI on Vercel or Netlify, API elsewhere): build `frontend/` with `VITE_API_BASE_URL=https://your-api`, and set `CORS_ALLOWED_ORIGINS` on the API.

For production traffic, set `ORS_API_KEY` (truck routing profile, your own quota) and consider `OPEN_METEO_API_KEY` and `REDIS_URL` (cache shared across workers).

---

## Configuration

See [`backend/.env.example`](backend/.env.example). The important variables:

| Variable | Default | Purpose |
|---|---|---|
| `ORS_API_KEY` | – | Use OpenRouteService `driving-hgv` and HeiGIT Pelias for city lookup |
| `ORS_BASE_URL` | `https://api.heigit.org/openrouteservice` | Directions endpoint. A custom routing or geocoding URL keeps Nominatim for place lookup. |
| `OSRM_BASE_URL` | public demo server | Point at your own OSRM |
| `TRUCK_SPEED_CAP_MPH` | 65 | Upper bound on segment speeds |
| `GEOCODER_COUNTRY_CODES` | `us,ca` | Keeps "Portland" in North America |
| `OPEN_METEO_API_KEY` | – | Commercial endpoint, higher limits |
| `HEATMAP_MAX_CELLS` / `HEATMAP_BUFFER_MILES` | 260 (100 in Docker) / 30 | Heatmap resolution and corridor width |
| `ANALYSIS_CACHE_SECONDS` | 600 | Cache for identical requests |
| `API_RATE_LIMIT` | 30/min | Per-IP throttle |
| `REDIS_URL` | – | Shared cache for multiple workers |

---

## Limitations and next steps

- **Free public services.** The OSRM demo server, Nominatim and Open-Meteo's free tier are rate-limited and best-effort. A request with 10-mile checkpoints on a 1,000-mile trip needs several hundred forecast points, close to Open-Meteo's free per-minute allowance. Caching softens this; for real use, set the keys above or self-host OSRM.
- **OSRM is a car profile.** The speed cap and HOS model correct most of the timing difference; OpenRouteService's truck profile (set `ORS_API_KEY`) also honours truck restrictions.
- **Sustained wind** is used for risk, as in the brief's table; gusts are shown for context. Switching to gusts would be a one-line change in `services/analysis.py`.
- **HOS model** assumes a fresh driver at departure and ignores the 14-hour window and 60/70-hour limits, which an 11-hour shift with one break never reaches.
- **Forecast resolution.** Open-Meteo's best-match model is about 3 km (HRRR) near-term in the US and coarser later; checkpoints are snapped to about 0.7 mi.
- **Map availability.** Waycast loads a regional map locally and switches to [OpenFreeMap](https://openfreemap.org/) vector tiles when ready. The map display needs no API key. If the service is blocked, the regional map stays available with simplified borders, highways and city labels. Reload to retry detailed tiles. Live routing and weather still require their respective services. To test the fallback, block `https://tiles.openfreemap.org/*`, reload and select **Storm demo**. All three routes and the weather timeline should work.
- **Regional data.** [Natural Earth](https://www.naturalearthdata.com/) supplies the public-domain overview. Rebuild it with [regional.py](frontend/scripts/regional.py). [Noto Sans Regular glyphs](https://tiles.openfreemap.org/fonts/Noto%20Sans%20Regular/0-255.pbf) are bundled under the [SIL Open Font License](frontend/public/maps/OFL.txt).
- **Map attribution.** OpenFreeMap uses [OpenMapTiles](https://openmaptiles.org/). Map tiles and underlying OSRM road data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright). The [demo profiles](backend/routing/services/denver_slc.json) contain simplified route geometry, cumulative miles and capped driving seconds from a December 14, 2026 OSRM comparison. The simulated storm is generated separately for illustration. Live weather comes from [Open-Meteo](https://open-meteo.com/).
- **Scope.** Check road restrictions, closures and official alerts before driving. This weather comparison cannot certify a safe trip.

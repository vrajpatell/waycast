# Architecture and design decisions

This document records the choices behind Waycast and the alternatives that were rejected. The README covers what the app does; this covers why it does it that way.

## Principles

1. **Correctness first.** Every number shown traces back to a pure, tested function.
2. **Pure core, thin edges.** `routing/domain/` has no I/O and no Django. `routing/providers/` turns external APIs into domain types. `services/analysis.py` is the only module that knows the whole pipeline.
3. **One round trip.** The browser makes one request per analysis. Everything needed to scrub the 48-hour forecast is in that response.
4. **Fail loudly and specifically.** Upstream errors name the service. User errors say what to change.

## Backend

### Request flow

`AnalyzeView` validates the input (DRF serializer), checks the request cache, and calls `analyze_trip()`. Domain errors map to 422, upstream failures to 502/503, and anything else to a 500 with a log entry.

### Three routes

Routing engines return between 0 and 2 alternatives, and fewer still on sparse corridors. `three_routes()`:

1. asks for alternatives,
2. keeps those that are *reasonable* (≤ 1.5× distance, ≤ 1.6× time of the fastest), *clean* (no spikes) and *distinct* (< 80 % overlap with every route already kept),
3. if fewer than three remain, requests 8 detour candidates in parallel (perpendicular offsets at 35/50/65 % of the trip, both sides) and fills the gaps from them, fastest first.

*Spike detection* (`has_spike`) catches the classic waypoint artefact: a via-point snapped onto a dead-end road, so the route drives in and back out. It looks for any point that comes back within 0.35 mi of a point it passed at least 4 miles earlier, using a spatial hash, so the check is O(n).

*Overlap* is the share of the candidate's sample points lying within 1.2 mi of an accepted route. Comparing distance and duration alone, as many implementations do, accepts two routes that differ by one interchange.

If only one or two distinct routes exist (an island, a single mountain pass), the API returns what exists and the UI says so, rather than inventing a fake alternative.

### Timeline and ETAs

`build_timeline()` produces, for every vertex, cumulative miles (scaled to the router's road distance) and cumulative **drive** seconds (from per-segment durations, with segments faster than the truck cap slowed to it). `hos.wall_clock_seconds()` maps drive time to elapsed time:

```
k        = shifts completed strictly before this moment = ceil(d / 11h) - 1
in_shift = d - k*11h
rest     = k * (10h + 0.5h) + (0.5h if in_shift > 8h else 0)
```

Arriving at exactly 8 h or 11 h needs no stop, which is why `k` counts shifts completed *strictly before* the moment and the break test uses `>`.

Geometry is simplified with Ramer–Douglas–Peucker extended with a second error term: a vertex is kept if dropping it would move the line more than ~40 m **or** shift interpolated time by more than 30 s. Ordinary RDP removes every vertex on a straight road even where the speed changes, which produced ETAs 25 minutes off in testing. A regression test covers this.

### Weather

* One fetch window covers both the checkpoints and the heatmap, so points shared by both are requested once.
* Chunks of 100 coordinates, 3 in parallel, each cached for 20 minutes under a hash of its points and hours.
* `parse_record` refuses units it doesn't recognise, instead of guessing.
* `HourlySeries.at()` handles the instantaneous-vs-accumulated distinction (see the README).

### Corridor grid

The heatmap needs values on a regular grid so every drawn cell covers the same area. Cell size is chosen from the area estimate (longest route × corridor width × 1.6) divided by the cell budget, then grown if the marked set still exceeds the budget. Cells are marked by walking each route in half-cell steps and testing the neighbouring cell centres against the buffer distance. Cost is linear in route length.

### Caching

| What | Key | TTL |
|---|---|---|
| Geocode | normalised query + country filter | 24 h |
| Weather chunk | points + hour window | 20 min |
| Whole analysis | normalised request | 10 min |

The default cache is in-process (LocMem). Set `REDIS_URL` to share it across Gunicorn workers or instances.

## Frontend

### State

`App` holds the analysis, the selected route, the forecast hour (a float), the heatmap metric and visibility, and the checkpoint being focused. There is no state library because the state is small and lives in one place. `RouteList` and `CheckpointTable` are memoised, so playback, which updates `hour` up to 60 times a second, doesn't re-render them.

### MapView

The map is imperative and is driven by effects, each with a narrow job:

| Effect | Runs when | Does |
|---|---|---|
| create | mount | map, sources, layers, event handlers (once) |
| data | new analysis | `setData`, markers, `fitBounds`, heat disc radius |
| selection | route selected | risk segments, rest stops, checkpoint emphasis, filters |
| time | hour/metric/visibility | two `setPaintProperty` calls + truck marker |
| focus | table row clicked | `easeTo` + popup |

Handlers read current props through a ref, so they are never re-registered. Re-registering on every update is a common leak in MapLibre + React code.

### Heatmap rendering

MapLibre's `heatmap` layer encodes **kernel density**: two adjacent Moderate cells render "hotter" than one Severe cell, and the result depends on how densely points are packed. That is wrong for values. Waycast uses a `circle` layer with `circle-blur: 1`. Each disc's radius is set in metres via an exponential-base-2 zoom interpolation, so neighbouring discs overlap into a continuous field at any zoom, and each one's colour is that cell's exact value.

Each feature carries `risk0..risk48`, `wind0..48`, `rain0..48` and `snow0..48`. The paint expression for hour 10.4 is `get(risk10)*0.6 + get(risk11)*0.4`, passed through a `step` (risk) or `interpolate` (raw metrics) whose stops are the risk-table thresholds. Changing the hour is one paint update, evaluated on the GPU.

### Truck position

`truckAt()` interpolates mileage between knots built from checkpoint ETAs plus two knots per rest stop (start and end, same mile), so the marker parks during breaks. The mile is then turned into a position along the geometry by binary search over cumulative distance.

## Testing strategy

* Domain functions: table-driven tests for boundaries and edge cases.
* Providers: parsing tests with literal payloads (units, missing values, unknown units).
* API: the full pipeline with deterministic fakes. The fake weather is a storm that drifts east over time, so the tests exercise real differences between routes, load-rule escalations and the ranking.
* Frontend: geometry and truck-position unit tests (Vitest) plus a strict TypeScript build.

## Rejected alternatives

| Option | Why not |
|---|---|
| Per-checkpoint weather requests | Hundreds of HTTP calls; the batched call set is about 4 requests |
| Heatmap from a raster weather tile service | Not tied to the truck's load; no exact values; extra vendor |
| MapLibre `heatmap` layer | Encodes density, not value (see above) |
| Streaming frames per slider move | Network latency on every scrub; one larger payload (gzip-compressed) is smoother |
| Linear ETA by distance | Wrong hour at checkpoints after slow sections or rest stops |
| Weighted-sum route score | Hides the brief's explicit priority order; lexicographic is what was asked for |

"""
End-to-end trip analysis.

    geocode (sequential) -> 3 routes -> truck timelines (speed cap + HOS)
    -> checkpoints every 10/25/50 mi with ETAs -> corridor grid
    -> ONE batched forecast fetch for checkpoints + grid (union of points, union of hours)
    -> risk per checkpoint at its ETA -> route summaries -> ranking
    -> 49-frame heatmap (departure + 0..48 h)
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from django.core.cache import cache

from ..domain.corridor import build_corridor_grid
from ..domain.forecast import HOUR, floor_hour
from ..domain.geo import haversine_mi
from ..domain.ranking import rank_key, rank_routes, summarize
from ..domain.risk import assess, rules_payload
from ..domain.timeline import build_timeline, downsample, iso, locate_rest_stops, sample_checkpoints, to_utc
from ..providers import geocoding, routing, weather
from ..providers.http import UpstreamError
from .demo import sample_trip, sample_weather


class AnalysisError(ValueError):
    """A problem with the request the user can fix (bad place, out-of-range date...)."""


@dataclass(frozen=True)
class Config:
    osrm_base_url: str = "https://router.project-osrm.org"
    ors_base_url: str = "https://api.heigit.org/openrouteservice"
    ors_api_key: str = ""
    nominatim_url: str = "https://nominatim.openstreetmap.org/search"
    geocoder_countries: str = "us,ca"
    open_meteo_url: str = "https://api.open-meteo.com/v1/forecast"
    open_meteo_api_key: str = ""
    truck_speed_cap_mph: float = 65.0
    heatmap_hours: int = 48
    heatmap_max_cells: int = 260
    heatmap_buffer_mi: float = 30.0
    max_departure_ahead_days: int = 7
    max_departure_past_hours: int = 3
    forecast_horizon_days: int = 16

    @classmethod
    def from_settings(cls) -> Config:
        from django.conf import settings

        return cls(**getattr(settings, "WAYCAST", {}))


def _routing_fetch(cfg: Config):
    if cfg.ors_api_key:
        return lambda pts, alts: routing.ors_routes(cfg.ors_base_url, cfg.ors_api_key, pts, alts)
    return lambda pts, alts: routing.osrm_routes(cfg.osrm_base_url, pts, alts)


def analyze_trip(
    *,
    origin: str,
    destination: str,
    departure: datetime,
    load_weight_lb: float,
    interval_miles: int,
    hos_enabled: bool = True,
    demo: bool = False,
    browser_weather: bool = False,
    records: list[dict] | None = None,
    cfg: Config | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    cfg = cfg or Config.from_settings()
    timings: dict[str, int] = {}
    clock = time.perf_counter()

    def lap(name: str) -> None:
        nonlocal clock
        t = time.perf_counter()
        timings[name] = int((t - clock) * 1000)
        clock = t

    now = to_utc(now or datetime.now(timezone.utc))
    dep = to_utc(departure).replace(second=0, microsecond=0)
    if dep < now - timedelta(hours=cfg.max_departure_past_hours):
        raise AnalysisError("Departure time is in the past. Pick a time from now onward.")
    if dep > now + timedelta(days=cfg.max_departure_ahead_days):
        raise AnalysisError(
            f"Departure must be within {cfg.max_departure_ahead_days} days so the whole trip "
            "and the 48-hour heatmap stay inside the forecast window."
        )

    if demo:
        o, d, timelines = sample_trip()
        detour_count = sum(t.via_detour for t in timelines)
        lap("snapshot_ms")
    else:
        # 1. Geocode. Sequential on purpose: Nominatim's usage policy allows one request per second.
        hosted_ors = cfg.ors_base_url.rstrip("/") == Config.ors_base_url and cfg.nominatim_url == Config.nominatim_url
        geo_options = {
            "base_url": cfg.nominatim_url,
            "country_codes": cfg.geocoder_countries,
            "pelias_key": cfg.ors_api_key if hosted_ors else "",
        }
        try:
            o = geocoding.geocode(origin, **geo_options)
            d = geocoding.geocode(destination, **geo_options)
        except geocoding.GeocodingError as exc:
            raise AnalysisError(str(exc)) from exc
        if haversine_mi(o.lat, o.lon, d.lat, d.lon) < 1.0:
            raise AnalysisError("Origin and destination are the same place.")
        lap("geocode_ms")

        # 2. Routes.
        profile = "hgv" if cfg.ors_api_key else "car"
        provider = cfg.ors_base_url if cfg.ors_api_key else cfg.osrm_base_url
        key = f"roads:v1:{provider}:{profile}:{cfg.truck_speed_cap_mph}:{o.lat}:{o.lon}:{d.lat}:{d.lon}"
        cached = cache.get(key)
        if cached is None:
            try:
                raw_routes, detour_count = routing.three_routes((o.lat, o.lon), (d.lat, d.lon), _routing_fetch(cfg))
            except routing.RoutingError as exc:
                raise AnalysisError(str(exc)) from exc
            # Label A/B/C by driving time so labels don't move when the ranking changes.
            timelines = sorted((build_timeline(r, cfg.truck_speed_cap_mph) for r in raw_routes), key=lambda t: t.drive_s)
            # Keep partial results stable between the planning and scoring requests.
            cache.set(key, (timelines, detour_count), 1200 if len(timelines) == 3 else 180)
        else:
            timelines, detour_count = cached
        lap("routing_ms")

    checkpoints = [sample_checkpoints(tl, dep, interval_miles, hos_enabled) for tl in timelines]
    last_eta = max(datetime.fromisoformat(cps[-1]["eta_iso"].replace("Z", "+00:00")) for cps in checkpoints)
    if last_eta > now + timedelta(days=cfg.forecast_horizon_days) - 2 * HOUR:
        raise AnalysisError(
            "This trip would end beyond the 16-day forecast horizon. Choose an earlier departure."
        )

    # 4. Corridor grid for the heatmap.
    longest = max(tl.distance_mi for tl in timelines)
    grid = build_corridor_grid(
        [downsample(tl.coords, tl.cum_miles, 3.0) for tl in timelines],
        [tl.distance_mi for tl in timelines],
        buffer_mi=cfg.heatmap_buffer_mi,
        max_cells=cfg.heatmap_max_cells,
    )
    lap("timeline_ms")

    # 5. One forecast window covering every checkpoint ETA and every heatmap frame.
    win_start = floor_hour(dep)
    hm_frames = cfg.heatmap_hours + 1
    win_end = max(win_start + HOUR * hm_frames, floor_hour(last_eta) + 2 * HOUR)
    cp_points = [(cp["lat"], cp["lon"]) for cps in checkpoints for cp in cps]
    points = cp_points + grid.points
    public_browser = browser_weather and not cfg.open_meteo_api_key and cfg.open_meteo_url == Config.open_meteo_url
    if demo:
        series = sample_weather(points, win_start, win_end)
    elif public_browser:
        try:
            series = weather.browser_forecast(points, win_start, win_end, records)
        except (KeyError, TypeError, ValueError, OverflowError, AttributeError, UpstreamError) as exc:
            raise AnalysisError("The forecast does not match this trip. Please compare again.") from exc
        if isinstance(series, dict):
            return series
    else:
        series = weather.fetch_series(points, win_start, win_end, base_url=cfg.open_meteo_url, api_key=cfg.open_meteo_api_key)
    cp_series, grid_series = series[: len(cp_points)], series[len(cp_points) :]
    lap("weather_ms")

    # 6. Score checkpoints at their ETA.
    routes: list[dict[str, Any]] = []
    k = 0
    for i, (tl, cps) in enumerate(zip(timelines, checkpoints)):
        for cp in cps:
            eta = datetime.fromisoformat(cp["eta_iso"].replace("Z", "+00:00"))
            wx = cp_series[k].at(eta)
            k += 1
            if wx is None:
                raise UpstreamError("Weather (Open-Meteo)", "missing checkpoint data at the truck’s ETA. Try another departure")
            cp["weather"] = wx
            cp["risk"] = assess(wx["wind_mph"], wx["rain_in_hr"], wx["snow_in_hr"], load_weight_lb).as_dict()
        letter = "ABC"[i]
        trip_s = cps[-1]["elapsed_seconds"]
        routes.append(
            {
                "id": letter,
                "label": f"Route {letter}",
                "provider": tl.provider,
                "via_detour": tl.via_detour,
                "distance_miles": round(tl.distance_mi, 6),
                "drive_seconds": int(round(tl.drive_s)),
                "rest_seconds": int(trip_s - round(tl.drive_s)),
                "trip_seconds": int(trip_s),
                "car_duration_seconds": int(round(tl.car_duration_s)),
                "departure_iso": iso(dep),
                "arrival_iso": cps[-1]["eta_iso"],
                "vertex_miles": [round(m, 6) for m in tl.cum_miles],
                "geometry": {"type": "LineString", "coordinates": tl.coords},
                "checkpoints": cps,
                "rest_stops": locate_rest_stops(tl, dep, hos_enabled),
                "summary": summarize(cps, tl.distance_mi),
            }
        )
    ranked, recommendation = rank_routes(routes)
    alternatives = departure_options(routes, cp_series, dep, load_weight_lb, now + timedelta(days=cfg.max_departure_ahead_days))
    lap("scoring_ms")

    # 7. Use the same ETA lookup for the corridor and the truck, including non-hour departures.
    instants = [dep + h * HOUR for h in range(hm_frames)]
    hm_risk, hm_wind, hm_rain, hm_snow = [], [], [], []
    for s in grid_series:
        r_row, w_row, p_row, n_row = [], [], [], []
        for instant in instants:
            wx = s.at(instant)
            if wx is None:
                for row in (r_row, w_row, p_row, n_row):
                    row.append(None)
                continue
            w, r, n = wx["wind_mph"], wx["rain_in_hr"], wx["snow_in_hr"]
            r_row.append(int(assess(w, r, n, load_weight_lb).level))
            w_row.append(w)
            p_row.append(r)
            n_row.append(n)
        hm_risk.append(r_row)
        hm_wind.append(w_row)
        hm_rain.append(p_row)
        hm_snow.append(n_row)
    lap("heatmap_ms")

    return {
        "request": {
            "demo": demo,
            "origin": origin,
            "destination": destination,
            "departure_iso": iso(dep),
            "load_weight_lb": load_weight_lb,
            "interval_miles": interval_miles,
            "hos_enabled": hos_enabled,
        },
        "origin": o.as_dict(),
        "destination": d.as_dict(),
        "generated_at": iso(now),
        "routes": ranked,
        "recommendation": recommendation,
        "departure_options": alternatives,
        "heatmap": {
            "start_iso": iso(dep),
            "frames": hm_frames,
            "cell": {"lat_deg": grid.cell_lat_deg, "lon_deg": grid.cell_lon_deg, "miles": round(grid.cell_mi, 2)},
            "points": [[lon, lat] for lat, lon in grid.points],
            "risk": hm_risk,
            "wind_mph": hm_wind,
            "rain_in_hr": hm_rain,
            "snow_in_hr": hm_snow,
        },
        "rules": rules_payload(),
        "meta": {
            "routing_provider": timelines[0].provider,
            "weather_provider": "simulated" if demo else "open-meteo",
            "browser_weather": public_browser and not demo,
            "routes_found": len(ranked),
            "routes_from_detours": detour_count,
            "truck_speed_cap_mph": cfg.truck_speed_cap_mph,
            "forecast_points": len(set((round(a, 2), round(b, 2)) for a, b in cp_points + grid.points)),
            "longest_route_miles": round(longest, 1),
            "timings_ms": timings,
        },
    }


def departure_options(routes, series, departure, load, latest):
    """Re-score fixed itineraries using the same point forecasts. Only compare complete windows."""
    options = []
    for delay in (3, 6, 12, 24):
        start = departure + delay * HOUR
        if start > latest:
            break
        forecasts = iter(series)
        candidates = []
        for route in routes:
            checkpoints = []
            for cp in route["checkpoints"]:
                wx = next(forecasts).at(start + timedelta(seconds=cp["elapsed_seconds"]))
                if wx is None:
                    break
                tier = assess(wx["wind_mph"], wx["rain_in_hr"], wx["snow_in_hr"], load).level
                checkpoints.append({"index": cp["index"], "segment_miles": cp["segment_miles"], "risk": {"level": tier}})
            else:
                candidates.append({
                    "id": route["id"],
                    "trip_seconds": route["trip_seconds"],
                    "summary": summarize(checkpoints, route["distance_miles"]),
                })
                continue
            break
        if len(candidates) == len(routes):
            best = min(candidates, key=rank_key)
            summary = best["summary"]
            options.append({
                "delay_hours": delay,
                "departure_iso": iso(start),
                "route_id": best["id"] if summary["max_risk"] < 5 else None,
                "summary": summary,
            })
    return options

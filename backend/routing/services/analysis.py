"""
End-to-end trip analysis.

    geocode (parallel) -> 3 routes -> truck timelines (speed cap + HOS)
    -> checkpoints every 10/25/50 mi with ETAs -> corridor grid
    -> ONE batched forecast fetch for checkpoints + grid (union of points, union of hours)
    -> risk per checkpoint at its ETA -> route summaries -> ranking
    -> 49-frame heatmap (departure hour + 0..48 h)
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from ..domain.corridor import build_corridor_grid
from ..domain.forecast import HOUR, floor_hour
from ..domain.geo import haversine_mi
from ..domain.ranking import rank_routes, summarize
from ..domain.risk import assess, rules_payload
from ..domain.timeline import build_timeline, downsample, iso, locate_rest_stops, sample_checkpoints, to_utc
from ..providers import geocoding, routing, weather


class AnalysisError(ValueError):
    """A problem with the request the user can fix (bad place, out-of-range date...)."""


@dataclass(frozen=True)
class Config:
    osrm_base_url: str = "https://router.project-osrm.org"
    ors_base_url: str = "https://api.openrouteservice.org"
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

    # 1. Geocode. Sequential on purpose: Nominatim's usage policy allows one request per second.
    try:
        o = geocoding.geocode(origin, base_url=cfg.nominatim_url, country_codes=cfg.geocoder_countries)
        d = geocoding.geocode(destination, base_url=cfg.nominatim_url, country_codes=cfg.geocoder_countries)
    except geocoding.GeocodingError as exc:
        raise AnalysisError(str(exc)) from exc
    if haversine_mi(o.lat, o.lon, d.lat, d.lon) < 1.0:
        raise AnalysisError("Origin and destination are the same place.")
    lap("geocode_ms")

    # 2. Routes.
    try:
        raw_routes, detour_count = routing.three_routes((o.lat, o.lon), (d.lat, d.lon), _routing_fetch(cfg))
    except routing.RoutingError as exc:
        raise AnalysisError(str(exc)) from exc
    lap("routing_ms")

    # 3. Truck timelines; label A/B/C by driving time so labels don't move when the ranking does.
    timelines = sorted((build_timeline(r, cfg.truck_speed_cap_mph) for r in raw_routes), key=lambda t: t.drive_s)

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
    series = weather.fetch_series(
        cp_points + grid.points,
        win_start,
        win_end,
        base_url=cfg.open_meteo_url,
        api_key=cfg.open_meteo_api_key,
    )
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
                raise AnalysisError("Forecast data does not cover this trip's timeline.")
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
                "distance_miles": round(tl.distance_mi, 1),
                "drive_seconds": int(round(tl.drive_s)),
                "rest_seconds": int(trip_s - round(tl.drive_s)),
                "trip_seconds": int(trip_s),
                "car_duration_seconds": int(round(tl.car_duration_s)),
                "departure_iso": iso(dep),
                "arrival_iso": cps[-1]["eta_iso"],
                "geometry": {"type": "LineString", "coordinates": tl.coords},
                "checkpoints": cps,
                "rest_stops": locate_rest_stops(tl, dep, hos_enabled),
                "summary": summarize(cps, tl.distance_mi),
            }
        )
    ranked, recommendation = rank_routes(routes)
    lap("scoring_ms")

    # 7. Heatmap frames: hour h covers [dep_hour + h, dep_hour + h + 1).
    hm_risk, hm_wind, hm_rain, hm_snow = [], [], [], []
    for s in grid_series:
        r_row, w_row, p_row, n_row = [], [], [], []
        for h in range(hm_frames):
            fr = s.frame(h) or (0.0, 0.0, 0.0)
            w, r, n = fr
            r_row.append(int(assess(w, r, n, load_weight_lb).level))
            w_row.append(round(w, 1))
            p_row.append(round(r, 3))
            n_row.append(round(n, 3))
        hm_risk.append(r_row)
        hm_wind.append(w_row)
        hm_rain.append(p_row)
        hm_snow.append(n_row)
    lap("heatmap_ms")

    return {
        "request": {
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
        "heatmap": {
            "start_iso": iso(win_start),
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
            "weather_provider": "open-meteo",
            "routes_found": len(ranked),
            "routes_from_detours": detour_count,
            "truck_speed_cap_mph": cfg.truck_speed_cap_mph,
            "forecast_points": len(set((round(a, 2), round(b, 2)) for a, b in cp_points + grid.points)),
            "longest_route_miles": round(longest, 1),
            "timings_ms": timings,
        },
    }

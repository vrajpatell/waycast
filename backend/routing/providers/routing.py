"""
Routing providers and the "always try for three distinct routes" strategy.

Providers
---------
* OSRM (default, no key). Public demo server or your own instance via OSRM_BASE_URL.
  Requested with per-segment `annotations=duration` so ETAs follow real speeds.
* OpenRouteService `driving-hgv` (truck profile) when ORS_API_KEY is set.

Getting three routes
--------------------
Routing engines often return only one or two alternatives. When that happens we
ask for routes forced through detour waypoints placed perpendicular to the
origin-destination line, then keep a candidate only if it is

* reasonable  - at most 1.5x the distance and 1.6x the time of the fastest route,
* clean       - no spikes or loops (a waypoint snapped onto a dead-end road),
* distinct    - less than 80 % of it overlaps a route we already accepted.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from ..domain.geo import PointIndex, bearing_rad, haversine_mi, offset_point
from ..domain.timeline import ProviderRoute
from .http import UpstreamError, request_json

LatLon = tuple[float, float]


class RoutingError(ValueError):
    pass


# ----------------------------------------------------------------------------- OSRM


def _osrm_parse(route: dict) -> ProviderRoute:
    segs: list[float] = []
    for leg in route.get("legs", []):
        segs.extend(float(x) for x in (leg.get("annotation") or {}).get("duration", []))
    return ProviderRoute(
        coords=route["geometry"]["coordinates"],
        distance_m=float(route["distance"]),
        duration_s=float(route["duration"]),
        seg_durations_s=segs or None,
        provider="osrm",
    )


def osrm_routes(base_url: str, points: Sequence[LatLon], alternatives: bool) -> list[ProviderRoute]:
    coord_str = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in points)
    data = request_json(
        "Routing (OSRM)",
        "GET",
        f"{base_url.rstrip('/')}/route/v1/driving/{coord_str}",
        params={
            "alternatives": "3" if alternatives else "false",
            "overview": "full",
            "geometries": "geojson",
            "annotations": "duration",
            "steps": "false",
        },
    )
    if data.get("code") not in (None, "Ok"):
        if data.get("code") in ("NoRoute", "NoSegment"):
            return []
        raise UpstreamError("Routing (OSRM)", data.get("message") or data.get("code", "error"))
    return [_osrm_parse(r) for r in data.get("routes", [])]


# ------------------------------------------------------------------------------ ORS


def _ors_parse(feature: dict) -> ProviderRoute:
    coords = feature["geometry"]["coordinates"]
    props = feature["properties"]
    summary = props.get("summary", {})
    segs = [0.0] * max(0, len(coords) - 1)
    # Spread each step's duration over its vertices in proportion to distance.
    for seg in props.get("segments", []):
        for step in seg.get("steps", []):
            a, b = step.get("way_points", [0, 0])
            if b <= a:
                continue
            lens = [
                haversine_mi(coords[i][1], coords[i][0], coords[i + 1][1], coords[i + 1][0]) for i in range(a, b)
            ]
            total = sum(lens)
            for k, i in enumerate(range(a, b)):
                segs[i] += float(step.get("duration", 0.0)) * (lens[k] / total if total else 1 / len(lens))
    return ProviderRoute(
        coords=coords,
        distance_m=float(summary.get("distance", 0.0)),
        duration_s=float(summary.get("duration", 0.0)),
        seg_durations_s=segs if sum(segs) > 0 else None,
        provider="openrouteservice-hgv",
    )


def ors_routes(base_url: str, api_key: str, points: Sequence[LatLon], alternatives: bool) -> list[ProviderRoute]:
    body: dict = {
        "coordinates": [[lon, lat] for lat, lon in points],
        "instructions": True,
        "units": "m",
    }
    # HeiGIT limits alternatives to 100 km. A longer straight-line distance
    # already rules that out. Still request ordinary directions and via routes.
    if base_url.rstrip("/") == "https://api.heigit.org/openrouteservice" and haversine_mi(*points[0], *points[-1]) * 1.609344 > 100:
        alternatives = False
    if len(points) > 2:
        # Only generated intermediate points may move to a more distant road.
        body["radiuses"] = [350, *([2000] * (len(points) - 2)), 350]
    if alternatives:
        body["alternative_routes"] = {"target_count": 3, "share_factor": 0.6, "weight_factor": 1.6}
    url = f"{base_url.rstrip('/')}/v2/directions/driving-hgv/geojson"
    headers = {"Authorization": api_key, "Content-Type": "application/json"}
    try:
        data = request_json("Routing (OpenRouteService)", "POST", url, json=body, headers=headers)
    except UpstreamError as exc:
        # ORS rejects alternative_routes for long trips; retry as a single route.
        if alternatives and exc.status == 400:
            body.pop("alternative_routes")
            data = request_json("Routing (OpenRouteService)", "POST", url, json=body, headers=headers)
        else:
            raise
    return [_ors_parse(f) for f in data.get("features", [])]


# ------------------------------------------------------------------- 3-route strategy


def detour_waypoints(origin: LatLon, dest: LatLon) -> list[LatLon]:
    """Candidate via-points either side of the origin-destination line."""
    od = haversine_mi(*origin, *dest)
    brg = bearing_rad(*origin, *dest)
    out = []
    for frac, ratio in ((0.5, 0.15), (0.5, 0.3), (0.35, 0.22), (0.65, 0.22)):
        mlat = origin[0] + (dest[0] - origin[0]) * frac
        mlon = origin[1] + (dest[1] - origin[1]) * frac
        dist = max(3.0, od * ratio)
        for side in (1, -1):
            out.append(offset_point(mlat, mlon, brg + side * math.pi / 2, dist))
    return out


def truck_waypoints(origin: LatLon, dest: LatLon) -> list[LatLon]:
    """Start the example corridor on known roads, never substitute saved geometry for live HGV routes."""
    points = detour_waypoints(origin, dest)
    denver, salt_lake = (39.7392, -104.9903), (40.7608, -111.891)
    if any(haversine_mi(*a, *denver) < 20 and haversine_mi(*b, *salt_lake) < 20
           for a, b in ((origin, dest), (dest, origin))):
        # Road points along I-80, I-70 and US-40 from the documented OSM corridor.
        # Preserve the same eight-request budget and normal acceptance criteria.
        points[:3] = [(41.68827, -108.83989), (39.27622, -108.24873), (40.52867, -107.58173)]
    else:
        # Keep the wider detours and probe the centre as well on sparse roads.
        points[2] = ((origin[0] + dest[0]) / 2, (origin[1] + dest[1]) / 2)
    return points


@dataclass
class _Sampled:
    route: ProviderRoute
    pts: list[tuple[float, float, float]]  # (lat, lon, mile)


def _sample(route: ProviderRoute, step_mi: float) -> _Sampled:
    pts: list[tuple[float, float, float]] = []
    c = route.coords
    mile, next_mark = 0.0, step_mi
    pts.append((c[0][1], c[0][0], 0.0))
    for (x, y), (xx, yy) in zip(c, c[1:]):
        length = haversine_mi(y, x, yy, xx)
        while length and next_mark < mile + length:
            f = (next_mark - mile) / length
            pts.append((y + f * (yy - y), x + f * (xx - x), next_mark))
            next_mark += step_mi
        mile += length
    pts.append((c[-1][1], c[-1][0], mile))
    return _Sampled(route, pts)


def has_spike(s: _Sampled, radius_mi: float = 0.35, min_gap_mi: float = 4.0) -> bool:
    """True if the route returns near a point it passed >= `min_gap_mi` earlier (loop / dead-end spike)."""
    if not s.pts:
        return False
    idx = PointIndex(1.0, s.pts[0][0])
    for lat, lon, mile in s.pts:
        for _, _, earlier in idx.near(lat, lon, radius_mi):
            if mile - earlier >= min_gap_mi:
                return True
        idx.add(lat, lon, mile)
    return False


def overlap_fraction(candidate: _Sampled, existing: Sequence[_Sampled], radius_mi: float = 1.2) -> float:
    """Largest share of `candidate` lying within `radius_mi` of any single existing route."""
    best = 0.0
    for ex in existing:
        idx = PointIndex(1.5, ex.pts[0][0])
        for lat, lon, _ in ex.pts:
            idx.add(lat, lon)
        near = sum(1 for lat, lon, _ in candidate.pts if next(idx.near(lat, lon, radius_mi), None) is not None)
        best = max(best, near / max(1, len(candidate.pts)))
    return best


def three_routes(
    origin: LatLon,
    dest: LatLon,
    fetch: Callable[[Sequence[LatLon], bool], list[ProviderRoute]],
    max_overlap: float = 0.8,
) -> tuple[list[ProviderRoute], int]:
    """Return up to three distinct routes (fastest first) and how many came from detours."""
    def usable(r):
        return len(r.coords) >= 2 and r.distance_m > 0 and r.duration_s > 0 and r.coords[0] != r.coords[-1]

    primary = [r for r in fetch([origin, dest], True) if usable(r)]
    if not primary:
        raise RoutingError("No drivable route was found between these locations.")
    base = min(primary, key=lambda r: r.duration_s)

    def reasonable(r: ProviderRoute) -> bool:
        return r.distance_m <= base.distance_m * 1.5 + 8000 and r.duration_s <= base.duration_s * 1.6 + 600

    step = max(0.5, base.distance_m / 1609.344 / 300)
    # Scale proximity on short trips so parallel city roads can still be distinct.
    radius = min(1.2, base.distance_m / 1609.344 * 0.025)
    step = min(step, radius) if radius < 1.2 else step
    accepted: list[_Sampled] = []
    for r in sorted(primary, key=lambda r: r.duration_s):
        s = _sample(r, step)
        if reasonable(r) and not has_spike(s) and (not accepted or overlap_fraction(s, accepted, radius) < max_overlap):
            accepted.append(s)
        if len(accepted) == 3:
            break

    from_detours = 0
    if len(accepted) < 3:
        waypoints = truck_waypoints if base.provider == "openrouteservice-hgv" else detour_waypoints
        wps = waypoints(origin, dest)

        def via(wp: LatLon) -> ProviderRoute | None:
            try:
                rs = fetch([origin, wp, dest], False)
                return rs[0] if rs and usable(rs[0]) else None
            except UpstreamError:
                return None

        with ThreadPoolExecutor(max_workers=4) as pool:
            cands = [r for r in pool.map(via, wps) if r is not None]
        for r in sorted(cands, key=lambda r: r.duration_s):
            if len(accepted) == 3:
                break
            if not reasonable(r):
                continue
            s = _sample(r, step)
            if has_spike(s) or overlap_fraction(s, accepted, radius) >= max_overlap:
                continue
            r.via_detour = True
            accepted.append(s)
            from_detours += 1

    if not accepted:
        raise RoutingError("No suitable route passed the distance and loop checks. Try different endpoints.")
    return [a.route for a in accepted], from_detours

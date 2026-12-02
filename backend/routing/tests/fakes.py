"""
Deterministic stand-ins for the external APIs, used by the API tests.

`fake_fetch_routes` returns curved polylines between origin and destination;
`fake_fetch_series` produces a moving storm so that routes genuinely differ in risk.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from routing.domain.forecast import HourlySeries, floor_hour
from routing.domain.geo import haversine_mi
from routing.domain.timeline import ProviderRoute
from routing.providers.geocoding import Place

PLACES = {
    "denver, co": Place("Denver, CO", "Denver, Colorado, United States", 39.7392, -104.9903),
    "salt lake city, ut": Place("Salt Lake City, UT", "Salt Lake City, Utah, United States", 40.7608, -111.8910),
    "chicago, il": Place("Chicago, IL", "Chicago, Illinois, United States", 41.8781, -87.6298),
    "minneapolis, mn": Place("Minneapolis, MN", "Minneapolis, Minnesota, United States", 44.9778, -93.2650),
}


def fake_geocode(query: str, **_):
    from routing.providers.geocoding import GeocodingError, parse_latlon

    ll = parse_latlon(query)
    if ll:
        return Place(query, query, *ll)
    try:
        return PLACES[query.strip().lower()]
    except KeyError:
        raise GeocodingError(f"Couldn't find a location matching '{query}'.") from None


def curved_line(a, b, bulge: float, n: int = 400) -> list[list[float]]:
    """(lat, lon) a -> b with a sideways sine bulge (degrees). Returns [lon, lat] coords."""
    (la1, lo1), (la2, lo2) = a, b
    dx, dy = lo2 - lo1, la2 - la1
    length = math.hypot(dx, dy) or 1.0
    px, py = -dy / length, dx / length
    out = []
    for i in range(n + 1):
        t = i / n
        off = bulge * math.sin(math.pi * t)
        out.append([lo1 + dx * t + px * off, la1 + dy * t + py * off])
    return out


def make_route(coords, mph: float = 60.0, provider: str = "fake") -> ProviderRoute:
    segs = []
    dist = 0.0
    for (lo1, la1), (lo2, la2) in zip(coords, coords[1:]):
        d = haversine_mi(la1, lo1, la2, lo2)
        dist += d
        segs.append(d / mph * 3600)
    return ProviderRoute(coords, dist * 1609.344, sum(segs), segs, provider)


def fake_fetch_routes(points, alternatives):
    a, b = points[0], points[-1]
    if alternatives:
        return [make_route(curved_line(a, b, 0.0), 62), make_route(curved_line(a, b, 0.9), 60)]
    # Detour request: bulge toward the waypoint side.
    wp = points[1]
    mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    dx, dy = b[1] - a[1], b[0] - a[0]
    side = 1 if (-(dy) * (wp[1] - mid[1]) + dx * (wp[0] - mid[0])) > 0 else -1
    mag = min(2.0, max(0.5, haversine_mi(*mid, *wp) / 69))
    return [make_route(curved_line(a, b, side * mag), 58)]


STORM_CENTER = (40.9, -108.2)  # NW Colorado / SW Wyoming
STORM_RADIUS_MI = 70.0


def storm(lat: float, lon: float, t: datetime, start: datetime) -> tuple[float, float, float]:
    """Wind (mph), rain (in), snow (in) for a storm drifting east at ~12 mph, peaking ~8 h in."""
    hours = (t - start).total_seconds() / 3600
    clat, clon = STORM_CENTER[0], STORM_CENTER[1] + hours * 12 / 53
    d = haversine_mi(lat, lon, clat, clon)
    strength = math.exp(-((hours - 8) / 10) ** 2)
    core = max(0.0, 1 - d / STORM_RADIUS_MI) * strength
    wind = 12 + 48 * core
    snow = 2.6 * core if core > 0.35 else 0.0
    rain = 0.3 * max(0.0, 1 - d / (STORM_RADIUS_MI * 2)) * strength
    return wind, rain, snow


def fake_fetch_series(points, start, end, **_):
    start = floor_hour(start)
    n = int((floor_hour(end) - start).total_seconds() // 3600) + 1
    out = []
    for lat, lon in points:
        w, g, r, s = [], [], [], []
        for h in range(n):
            t = start + timedelta(hours=h)
            wi, ra, sn = storm(lat, lon, t, start)
            w.append(round(wi, 1))
            g.append(round(wi * 1.35, 1))
            r.append(round(ra, 3))
            s.append(round(sn, 3))
        out.append(HourlySeries(start, w, g, r, s))
    return out


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)

"""Nominatim (OpenStreetMap) geocoding, with "lat, lon" pass-through."""
from __future__ import annotations

import re
from dataclasses import dataclass

from django.core.cache import cache

from .http import request_json

_LATLON = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*$")


class GeocodingError(ValueError):
    pass


@dataclass(frozen=True)
class Place:
    query: str
    name: str
    lat: float
    lon: float

    def as_dict(self) -> dict:
        return {"query": self.query, "name": self.name, "lat": self.lat, "lon": self.lon}


def parse_latlon(text: str) -> tuple[float, float] | None:
    m = _LATLON.match(text)
    if not m:
        return None
    lat, lon = float(m.group(1)), float(m.group(2))
    if -90 <= lat <= 90 and -180 <= lon <= 180:
        return lat, lon
    return None


def geocode(query: str, *, base_url: str, country_codes: str = "", ttl_s: int = 86400) -> Place:
    q = query.strip()
    if not q:
        raise GeocodingError("Location cannot be empty.")
    ll = parse_latlon(q)
    if ll:
        return Place(q, f"{ll[0]:.4f}, {ll[1]:.4f}", ll[0], ll[1])

    key = f"geo:v1:{country_codes}:{q.lower()}"
    hit = cache.get(key)
    if hit:
        return Place(**hit)

    params = {"q": q, "format": "jsonv2", "limit": 1, "addressdetails": 0}
    if country_codes:
        params["countrycodes"] = country_codes
    results = request_json("Geocoder (Nominatim)", "GET", base_url, params=params)
    if not results:
        raise GeocodingError(f"Couldn't find a location matching '{q}'. Try adding a state, e.g. 'Denver, CO'.")
    top = results[0]
    place = Place(q, top.get("display_name", q), float(top["lat"]), float(top["lon"]))
    cache.set(key, place.__dict__, ttl_s)
    return place

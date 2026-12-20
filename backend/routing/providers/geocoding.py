"""Nominatim or HeiGIT Pelias geocoding, with "lat, lon" pass-through."""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass

from django.core.cache import cache

from .http import UpstreamError, request_json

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


def geocode(query: str, *, base_url: str, country_codes: str = "", ttl_s: int = 86400, pelias_key: str = "") -> Place:
    q = query.strip()
    if not q:
        raise GeocodingError("Location cannot be empty.")
    ll = parse_latlon(q)
    if ll:
        return Place(q, f"{ll[0]:.4f}, {ll[1]:.4f}", ll[0], ll[1])

    if pelias_key:
        base_url = "https://api.heigit.org/pelias/v1/search"
    key = "geo:v2:" + hashlib.sha256(f"{base_url}:{country_codes}:{q.lower()}".encode()).hexdigest()
    hit = cache.get(key)
    if hit:
        return Place(**hit)

    if pelias_key:
        params = {"text": q, "size": 1}
        if country_codes:
            params["boundary.country"] = country_codes.upper()
        data = request_json(
            "Geocoder (HeiGIT)", "GET", base_url, params=params, headers={"Authorization": pelias_key},
        )
        features = data.get("features") if isinstance(data, dict) else None
        if not isinstance(features, list):
            raise UpstreamError("Geocoder (HeiGIT)", "invalid response")
        if not features:
            raise GeocodingError(f"Couldn't find a location matching '{q}'. Try adding a state.")
        try:
            feature = features[0]
            lon, lat = map(float, feature["geometry"]["coordinates"][:2])
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError
            place = Place(q, feature.get("properties", {}).get("label") or q, lat, lon)
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            raise UpstreamError("Geocoder (HeiGIT)", "invalid location data") from exc
        cache.set(key, place.__dict__, ttl_s)
        return place

    params = {"q": q, "format": "jsonv2", "limit": 1, "addressdetails": 0}
    if country_codes:
        params["countrycodes"] = country_codes
    if base_url.startswith("https://nominatim.openstreetmap.org/"):
        deadline = time.monotonic() + 6
        while not cache.add("geo:public-slot", True, timeout=1):
            if time.monotonic() > deadline:
                raise UpstreamError("Geocoder (Nominatim)", "busy, please try again shortly", 429)
            time.sleep(0.1)
    results = request_json("Geocoder (Nominatim)", "GET", base_url, params=params)
    if not results:
        raise GeocodingError(f"Couldn't find a location matching '{q}'. Try adding a state, e.g. 'Denver, CO'.")
    top = results[0]
    place = Place(q, top.get("display_name", q), float(top["lat"]), float(top["lon"]))
    cache.set(key, place.__dict__, ttl_s)
    return place

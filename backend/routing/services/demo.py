"""Explicit demo only. Saved OSRM road profiles and a hypothetical moving storm."""
import json
import math
from pathlib import Path

from ..domain.forecast import HOUR, HourlySeries
from ..domain.geo import haversine_mi
from ..domain.timeline import TruckTimeline
from ..providers.geocoding import Place


def sample_trip():
    data = json.loads(Path(__file__).with_name("denver_slc.json").read_text())
    return Place(**data["origin"]), Place(**data["destination"]), [
        TruckTimeline(**item) for item in data["timelines"]
    ]


def sample_weather(points, start, end):
    rows = []
    for lat, lon in points:
        wind, rain, snow = [], [], []
        for hour in range((end - start) // HOUR + 1):
            distance = haversine_mi(lat, lon, 41.6, -109.8 + hour * 0.28)
            intensity = math.exp(-((hour - 5) / 8) ** 2)
            core = max(0, 1 - distance / 108) * intensity
            wind.append(round(13 + 42 * core, 1))
            rain.append(round(0.32 * max(0, 1 - distance / 180) * intensity, 3))
            snow.append(round(1.5 * core, 3))
        rows.append(HourlySeries(start, wind, [round(w * 1.2, 1) for w in wind], rain, snow))
    return rows

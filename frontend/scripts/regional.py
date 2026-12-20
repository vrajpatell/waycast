"""Rebuild the small-scale overview from public-domain Natural Earth zip files.

Install pyshp and shapely 2, then run python scripts/regional.py from frontend.
Sources are cached in a temporary directory for the duration of the build.
"""
import json
import tempfile
import unicodedata
from pathlib import Path
from urllib.request import urlretrieve

import shapefile
from shapely import MultiLineString, MultiPolygon, get_parts, line_merge, to_geojson
from shapely.geometry import shape

features = []


def add(kind, geometry, **properties):
    features.append({
        "type": "Feature",
        "properties": {"kind": kind, **properties},
        "geometry": json.loads(to_geojson(geometry), parse_float=lambda n: round(float(n), 3)),
    })


def records(folder, name):
    scale = folder.split("_")[0]
    archive = f"ne_{scale}_{name}.zip"
    url = f"https://naturalearth.s3.amazonaws.com/{folder}/{archive}"
    path = Path(tmp) / archive
    urlretrieve(url, path)
    with shapefile.Reader(str(path)) as data:
        yield from data.iterShapeRecords()


with tempfile.TemporaryDirectory() as tmp:
    for name in ("land", "lakes"):
        parts = []
        for row in records("50m_physical", name):
            for poly in get_parts(shape(row.shape)):
                if poly.area >= 0.15:
                    parts.append(poly.simplify(0.08))
        add(name, MultiPolygon(parts))

    for kind, name in (("country", "admin_0_boundary_lines_land"),
                       ("state", "admin_1_states_provinces_lines"), ("highway", "roads")):
        lines = []
        for row in records("10m_cultural" if kind == "highway" else "50m_cultural", name):
            r = row.record
            if kind == "highway" and not (r.level == "Interstate" or
                                          (r.type == "Major Highway" and r.sov_a3 in ("CAN", "MEX"))):
                continue
            if kind == "state" and r.ADM0_A3 not in ("USA", "CAN", "MEX"):
                continue
            lines.extend(get_parts(shape(row.shape)))
        add(kind, line_merge(MultiLineString(lines)).simplify(0.04 if kind == "highway" else 0.08))

    for row in records("10m_cultural", "populated_places_simple"):
        r = row.record
        if r.adm0_a3 in ("USA", "CAN", "MEX") or r.scalerank <= 2:
            name = unicodedata.normalize("NFKD", r.nameascii).encode("ascii", "ignore").decode()
            add("city", shape(row.shape), name=name, rank=r.scalerank)

out = Path(__file__).resolve().parents[1] / "public/maps/regional.geojson"
out.write_text(json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":")) + "\n")

from django.core.cache import cache

from routing.providers import geocoding, routing
from routing.services.analysis import Config


def test_pelias_uses_header_and_geojson_order(monkeypatch):
    cache.clear()
    calls = []

    def search(service, method, url, **kwargs):
        calls.append(url)
        assert url == "https://api.heigit.org/pelias/v1/search"
        assert kwargs["headers"] == {"Authorization": "test-credential"}
        assert kwargs["params"] == {"text": "Denver, CO", "size": 1, "boundary.country": "US,CA"}
        return {"features": [{"geometry": {"coordinates": [-105, 39.74]}, "properties": {"label": "Denver"}}]}

    monkeypatch.setattr(geocoding, "request_json", search)
    for query in ("Denver, CO", "Denver, CO", "39.74,-105"):
        place = geocoding.geocode(query, base_url=Config.nominatim_url, country_codes="us,ca", pelias_key="test-credential")
        assert (place.lat, place.lon) == (39.74, -105)
    assert len(calls) == 1


def test_hosted_hgv_avoids_unsupported_long_alternative_requests(monkeypatch):
    calls = []

    def directions(service, method, url, **kwargs):
        assert url == "https://api.heigit.org/openrouteservice/v2/directions/driving-hgv/geojson"
        assert kwargs["headers"]["Authorization"] == "test-credential"
        calls.append(kwargs["json"])
        return {"features": []}

    monkeypatch.setattr(routing, "request_json", directions)
    for end in [(40.76, -111.89), (39.8, -105)]:
        routing.ors_routes(Config.from_settings().ors_base_url, "test-credential", [(39.74, -105), end], True)
    assert "alternative_routes" not in calls[0]
    assert calls[1]["alternative_routes"]["target_count"] == 3


def test_truck_waypoints_are_live_queries_in_both_directions():
    from .fakes import curved_line, make_route

    denver, salt_lake = (39.74, -105), (40.76, -111.89)
    assert routing.truck_waypoints(denver, salt_lake)[:3] == routing.truck_waypoints(salt_lake, denver)[:3]
    calls = []

    def fetch(points, alternatives):
        calls.append(points)
        return [make_route(curved_line(points[0], points[-1], 0.0), provider="openrouteservice-hgv")]

    routes, detours = routing.three_routes(denver, salt_lake, fetch)
    assert len(calls) == 9
    assert all(q[0] == denver and q[-1] == salt_lake for q in calls)
    assert len(routes) == 1 and detours == 0  # identical live alternatives stay excluded

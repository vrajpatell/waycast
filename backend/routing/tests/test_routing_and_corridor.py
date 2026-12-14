import math

from routing.domain.corridor import build_corridor_grid
from routing.domain.geo import haversine_mi, simplify_indices
from routing.providers.routing import _sample, detour_waypoints, has_spike, three_routes

from .fakes import curved_line, make_route

DEN = (39.7392, -104.9903)
SLC = (40.7608, -111.8910)


class TestThreeRoutes:
    def test_detours_fill_up_to_three_distinct_routes(self):
        calls = []

        def fetch(points, alternatives):
            calls.append(len(points))
            if alternatives:
                return [make_route(curved_line(DEN, SLC, 0.0))]
            wp = points[1]
            side = 1 if wp[0] > (DEN[0] + SLC[0]) / 2 else -1
            return [make_route(curved_line(DEN, SLC, side * 0.8), 58)]

        routes, from_detours = three_routes(DEN, SLC, fetch)
        assert len(routes) == 3 and from_detours == 2
        assert all(r.via_detour for r in routes[1:])
        assert calls[0] == 2 and set(calls[1:]) == {3}

    def test_duplicate_alternatives_are_dropped(self):
        base = make_route(curved_line(DEN, SLC, 0.0))
        nearly_same = make_route(curved_line(DEN, SLC, 0.005))

        def fetch(points, alternatives):
            return [base, nearly_same] if alternatives else [nearly_same]

        routes, _ = three_routes(DEN, SLC, fetch)
        assert len(routes) == 1

    def test_unreasonably_long_detours_are_rejected(self):
        def fetch(points, alternatives):
            if alternatives:
                return [make_route(curved_line(DEN, SLC, 0.0))]
            return [make_route(curved_line(DEN, SLC, 4.0), 60)]  # huge bulge -> > 1.5x distance

        routes, _ = three_routes(DEN, SLC, fetch)
        assert len(routes) == 1

    def test_spike_detection(self):
        line = curved_line(DEN, SLC, 0.0, n=200)
        mid = line[100]
        spur = [[mid[0], mid[1] + 0.1 * k / 10] for k in range(1, 11)]
        spiky = line[:101] + spur + spur[::-1] + line[101:]
        assert has_spike(_sample(make_route(spiky), 0.5))
        assert not has_spike(_sample(make_route(line), 0.5))

    def test_waypoints_are_on_both_sides(self):
        wps = detour_waypoints(DEN, SLC)
        assert len(wps) == 8
        assert any(w[0] > 40.5 for w in wps) and any(w[0] < 39.9 for w in wps)


def test_corridor_grid_is_bounded_regular_and_near_routes():
    routes = [[(lat, lon) for lon, lat in curved_line(DEN, SLC, b, n=150)] for b in (0.0, 0.8, -0.8)]
    grid = build_corridor_grid(routes, [370, 400, 400], buffer_mi=30, max_cells=260)
    assert 50 < len(grid.points) <= 260
    lats = sorted({p[0] for p in grid.points})
    steps = {round(b - a, 3) for a, b in zip(lats, lats[1:])}
    assert all(math.isclose(s % grid.cell_lat_deg, 0, abs_tol=2e-3) or math.isclose(s % grid.cell_lat_deg, grid.cell_lat_deg, abs_tol=2e-3) for s in steps)
    for lat, lon in grid.points:
        nearest = min(haversine_mi(lat, lon, a, b) for r in routes for a, b in r)
        assert nearest <= 30 + grid.cell_mi


def test_simplify_keeps_corners():
    line = [[0, 0], [1, 0.00001], [2, 0], [2, 1], [2, 2]]
    assert simplify_indices(line, 0.001) == [0, 2, 4]


def test_osrm_payload_parsing_concatenates_leg_annotations():
    from routing.domain.timeline import build_timeline
    from routing.providers.routing import _osrm_parse

    payload = {
        "distance": 30000.0,
        "duration": 1500.0,
        "geometry": {"type": "LineString", "coordinates": [[-105.0, 39.7], [-104.9, 39.7], [-104.8, 39.7], [-104.7, 39.7]]},
        "legs": [
            {"annotation": {"duration": [300.0, 300.0]}},  # via-point leg 1
            {"annotation": {"duration": [900.0]}},  # leg 2 (slow)
        ],
    }
    r = _osrm_parse(payload)
    assert r.seg_durations_s == [300.0, 300.0, 900.0] and r.provider == "osrm"
    tl = build_timeline(r, speed_cap_mph=0)
    assert tl.drive_s == 1500.0


def test_ors_payload_parsing_spreads_step_durations():
    from routing.providers.routing import _ors_parse

    feature = {
        "geometry": {"coordinates": [[-105.0, 39.7], [-104.9, 39.7], [-104.8, 39.7]]},
        "properties": {
            "summary": {"distance": 17000.0, "duration": 1000.0},
            "segments": [{"steps": [{"duration": 400.0, "way_points": [0, 1]}, {"duration": 600.0, "way_points": [1, 2]}]}],
        },
    }
    r = _ors_parse(feature)
    assert r.seg_durations_s == [400.0, 600.0] and r.provider == "openrouteservice-hgv"


def test_no_usable_geometry_is_a_routing_error():
    import pytest

    from routing.providers.routing import RoutingError

    with pytest.raises(RoutingError):
        three_routes(DEN, SLC, lambda *_: [make_route([[0, 0]])])

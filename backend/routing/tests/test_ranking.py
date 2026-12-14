from routing.domain.ranking import rank_routes, summarize


def route(rid, trip_h, nt=0.0, sev=0.0, high=0.0, avg=1.0):
    return {
        "id": rid,
        "label": f"Route {rid}",
        "trip_seconds": int(trip_h * 3600),
        "summary": {"no_travel_miles": nt, "severe_miles": sev, "high_miles": high, "avg_risk": avg},
    }


def ids(routes):
    return [r["id"] for r in routes]


def test_priority_order_matches_brief():
    ranked, rec = rank_routes(
        [
            route("A", 5, nt=10),  # fastest, but No Travel
            route("B", 6, sev=25),
            route("C", 7, high=40),
            route("D", 9, avg=1.2),
            route("E", 8, avg=1.2),
        ]
    )
    assert ids(ranked) == ["E", "D", "C", "B", "A"]
    assert ranked[0]["recommended"] and ranked[0]["rank"] == 1
    assert rec["route_id"] == "E" and rec["status"] == "clear"


def test_severe_beats_high_beats_avg():
    ranked, _ = rank_routes([route("A", 5, sev=10), route("B", 9, high=200, avg=3.0)])
    assert ids(ranked) == ["B", "A"]


def test_sub_mile_risk_beats_travel_time():
    ranked, rec = rank_routes([route("A", 9, high=0.4, avg=1.02), route("B", 6, high=0.0, avg=1.0)])
    assert ids(ranked) == ["B", "A"]
    ranked, rec = rank_routes([route("A", 6, high=0.4, avg=1.02), route("B", 9)])
    assert ids(ranked) == ["B", "A"]
    assert "0.4 fewer High-risk miles" in rec["reasons"][0]


def test_explanations_name_the_deciding_criterion_and_tradeoff():
    _, rec = rank_routes([route("A", 5, sev=30), route("B", 6.5)])
    assert rec["route_id"] == "B"
    assert rec["reasons"] == ["Route B has 30 fewer Severe miles than Route A, at the cost of 1h 30m more travel time."]


def test_all_routes_no_travel_is_flagged():
    _, rec = rank_routes([route("A", 5, nt=20), route("B", 6, nt=5)])
    assert rec["status"] == "no_travel" and rec["route_id"] is None
    assert "delaying departure" in rec["headline"]


def test_summary_is_mile_weighted():
    cps = [
        {"index": 0, "segment_miles": 25, "risk": {"level": 1}},
        {"index": 1, "segment_miles": 25, "risk": {"level": 4}},
        {"index": 2, "segment_miles": 50, "risk": {"level": 3}},
    ]
    s = summarize(cps, 100)
    assert (s["low_miles"], s["severe_miles"], s["high_miles"]) == (25, 25, 50)
    assert s["avg_risk"] == 2.75  # (25*1 + 25*4 + 50*3) / 100
    assert s["max_risk_label"] == "Severe" and s["worst_checkpoint_index"] == 1


def test_small_differences_cannot_hide_hazard_or_skip_tiebreak():
    ranked, _ = rank_routes([route("A", 1, nt=0.001), route("B", 2, avg=1.001), route("C", 3)])
    assert ids(ranked) == ["C", "B", "A"]

"""Unit tests for the hand-written Dijkstra / A* engine and cost model."""
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.config import DEFAULT_PENALTIES, penalty_for  # noqa: E402
from app.graph import Graph  # noqa: E402


class N:
    def __init__(self, id, lat=0.0, lng=0.0):
        self.id, self.name, self.lat, self.lng = id, id, lat, lng


class R:
    def __init__(self, id, a, b, d=1.0, speed=60.0):
        self.id, self.from_node, self.to_node = id, a, b
        self.distance_km, self.speed_limit, self.bidirectional = d, speed, True


class I:
    def __init__(self, id, road_id, type, severity=3):
        self.id, self.road_id, self.type, self.severity = id, road_id, type, severity
        self.status, self.expires_at = "ACTIVE", None


# A-B-C direct (2 km) vs A-D-C detour (4 km); all roads 60 km/h so 1 km = 1 min.
NODES = [N("A", 0, 0), N("B", 0, 0.02), N("C", 0, 0.04), N("D", 0.02, 0.02)]
ROADS = [R(1, "A", "B"), R(2, "B", "C"), R(3, "A", "D", 2.0), R(4, "D", "C", 2.0)]


def graph(incidents=None):
    by_road = {}
    for i in incidents or []:
        by_road.setdefault(i.road_id, []).append(i)
    return Graph(NODES, ROADS, by_road, DEFAULT_PENALTIES)


def test_clear_road_shortest_and_fastest_agree():
    g = graph()
    path, roads = g.search("A", "C", "FASTEST")
    assert path == ["A", "B", "C"]
    s = g.summarize(path, roads)
    assert s["total_distance_km"] == 2.0
    assert s["estimated_time_min"] == 2.0


def test_closure_forces_detour():
    g = graph([I(9, 2, "ROAD_CLOSURE")])
    path, _ = g.search("A", "C", "FASTEST")
    assert path == ["A", "D", "C"]


def test_all_paths_blocked_returns_none():
    g = graph([I(9, 2, "ROAD_CLOSURE"), I(10, 4, "ROAD_CLOSURE")])
    assert g.search("A", "C", "FASTEST") is None


def test_accident_penalty_can_make_detour_faster():
    # Direct: 2 min * (1 + 0.5) on road 1 leg... accident on road 1 (A-B):
    # A-B becomes 1 * 1.5 = 1.5 min, B-C 1 min -> 2.5 total; detour is 4. Direct still wins.
    g = graph([I(9, 1, "ACCIDENT", severity=5)])  # +0.9 -> A-B 1.9, total 2.9 < 4
    path, _ = g.search("A", "C", "FASTEST")
    assert path == ["A", "B", "C"]
    # Flooding sev 5 (+1.3) on both direct roads: 2 * 2.3 = 4.6 > detour 4 -> detour wins.
    g2 = graph([I(9, 1, "FLOODING", severity=5), I(10, 2, "FLOODING", severity=5)])
    path2, _ = g2.search("A", "C", "FASTEST")
    assert path2 == ["A", "D", "C"]


def test_shortest_ignores_penalties_but_not_closures():
    g = graph([I(9, 1, "FLOODING", severity=5), I(10, 2, "FLOODING", severity=5)])
    path, _ = g.search("A", "C", "SHORTEST")
    assert path == ["A", "B", "C"]  # 2 km beats 4 km when only distance counts


def test_astar_matches_dijkstra():
    g = graph([I(9, 1, "ACCIDENT", severity=3)])
    d = g.search("A", "C", "FASTEST", "dijkstra")
    a = g.search("A", "C", "FASTEST", "astar")
    assert d[0] == a[0]


def _seed_graph(incidents=None):
    import json as _json

    seed_path = os.path.join(os.path.dirname(__file__), "..", "data", "seed.json")
    data = _json.load(open(seed_path))
    nodes = [N(n["id"], n["lat"], n["lng"]) for n in data["nodes"]]

    class SR(R):
        def __init__(self, id, a, b, d, speed):
            super().__init__(id, a, b, d, speed)

    roads = [SR(i + 1, r["from"], r["to"], r["distance_km"], r.get("speed_limit", 40)) for i, r in enumerate(data["roads"])]
    by_road = {}
    for inc in incidents or []:
        by_road.setdefault(inc.road_id, []).append(inc)
    return Graph(nodes, roads, by_road, DEFAULT_PENALTIES), nodes, roads


def test_astar_matches_dijkstra_on_real_seed_data():
    """Regression test for the A* f-cost bug: on the real Lahore network,
    A* must return the same cost as Dijkstra for every pair and priority,
    with and without incidents."""
    import itertools

    scenarios = [
        [],
        None,  # filled below with incidents on real road ids
    ]
    g0, nodes, roads = _seed_graph()
    scenarios[1] = [I(901, roads[0].id, "ROAD_CLOSURE"), I(902, roads[5].id, "FLOODING", severity=4), I(903, roads[10].id, "ACCIDENT", severity=3)]
    ids = [n.id for n in nodes]
    for incidents in scenarios:
        g, _, _ = _seed_graph(incidents)
        for origin, dest in itertools.permutations(ids, 2):
            for priority in ("FASTEST", "SAFEST", "SHORTEST"):
                d = g.search(origin, dest, priority, "dijkstra")
                a = g.search(origin, dest, priority, "astar")
                assert (d is None) == (a is None), (origin, dest, priority)
                if d is not None:
                    dc = g.summarize(*d)["total_cost"]
                    ac = g.summarize(*a)["total_cost"]
                    assert abs(dc - ac) < 0.01, (origin, dest, priority, dc, ac)


def test_penalty_table_values():
    assert penalty_for(DEFAULT_PENALTIES, "ACCIDENT", 3) == 0.5
    assert penalty_for(DEFAULT_PENALTIES, "OBSTRUCTION", 3) == 0.3
    assert penalty_for(DEFAULT_PENALTIES, "FLOODING", 3) == 0.8


def test_expired_incident_is_filtered_by_service_layer():
    from app.service import active_incidents_by_road

    class FakeQuery:
        def __init__(self, items):
            self._items = items

        def filter(self, *a):
            return self

        def all(self):
            return self._items

    class FakeDB:
        def __init__(self, items):
            self._items = items

        def query(self, *a):
            return FakeQuery(self._items)

    old = I(1, 1, "ACCIDENT")
    old.expires_at = datetime.utcnow() - timedelta(hours=1)
    fresh = I(2, 1, "ACCIDENT")
    by_road = active_incidents_by_road(FakeDB([old, fresh]))
    assert [i.id for i in by_road[1]] == [2]

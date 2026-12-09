"""Shared service logic: build the live graph from the DB and keep route
watches up to date when incidents change."""
import json
from datetime import datetime

from .config import get_penalties
from .graph import Graph
from .timeutil import utcnow
from .models import Incident, Node, Road, RouteWatch


def active_incidents_by_road(db, now=None):
    now = now or utcnow()
    incidents = db.query(Incident).filter(Incident.status == "ACTIVE").all()
    by_road = {}
    for inc in incidents:
        if inc.expires_at is not None and inc.expires_at <= now:
            continue  # expired incidents no longer affect routes
        by_road.setdefault(inc.road_id, []).append(inc)
    return by_road


def build_graph(db) -> Graph:
    nodes = db.query(Node).all()
    roads = db.query(Road).all()
    return Graph(nodes, roads, active_incidents_by_road(db), get_penalties(db))


def compute_route(db, origin, destination, priority="FASTEST", algorithm="dijkstra", alternatives_count=0):
    """Returns (result_dict, graph) or (None, graph) when no path exists."""
    graph = build_graph(db)
    found = graph.search(origin, destination, priority, algorithm)
    if not found:
        return None, graph
    path_nodes, path_roads = found
    summary = graph.summarize(path_nodes, path_roads)
    result = {
        "origin": origin,
        "destination": destination,
        "priority": priority,
        "path": [
            {"id": n.id, "name": n.name, "lat": n.lat, "lng": n.lng}
            for n in (graph.nodes[i] for i in path_nodes)
        ],
        "roads": [
            {
                "id": r.id,
                "from": r.from_node,
                "to": r.to_node,
                "distance_km": r.distance_km,
                "speed_limit": r.speed_limit,
            }
            for r in path_roads
        ],
        "total_distance_km": summary["total_distance_km"],
        "total_cost": summary["total_cost"],
        "estimated_time_min": summary["estimated_time_min"],
        "incidents_affecting_route": [i.id for i in summary["incidents"]],
    }
    if alternatives_count:
        result["alternatives"] = find_alternatives(db, graph, origin, destination, priority, path_nodes, path_roads, alternatives_count)
    return result, graph


def find_alternatives(db, graph, origin, destination, priority, best_nodes, best_roads, count):
    """Up to `count` alternative routes: recompute with each road of the
    best route banned in turn; keep distinct paths, cheapest first."""
    nodes = db.query(Node).all()
    roads = db.query(Road).all()
    by_road = active_incidents_by_road(db)
    penalties = get_penalties(db)
    seen = {tuple(best_nodes)}
    alts = []
    for road in best_roads:
        g2 = Graph(nodes, roads, by_road, penalties, banned_road_ids=frozenset({road.id}))
        found = g2.search(origin, destination, priority, "dijkstra")
        if not found:
            continue
        p_nodes, p_roads = found
        if tuple(p_nodes) in seen:
            continue
        seen.add(tuple(p_nodes))
        s = g2.summarize(p_nodes, p_roads)
        alts.append(
            {
                "path": p_nodes,
                "path_names": [g2.nodes[i].name for i in p_nodes],
                "road_ids": [r.id for r in p_roads],
                "total_distance_km": s["total_distance_km"],
                "total_cost": s["total_cost"],
                "estimated_time_min": s["estimated_time_min"],
            }
        )
    # Sort by the same quantity the main route optimised for.
    if priority == "FASTEST":
        alts.sort(key=lambda a: a["estimated_time_min"])
    else:
        alts.sort(key=lambda a: a["total_cost"])
    return alts[:count]


def refresh_watches(db, trigger: str):
    """Recompute every saved watch after an incident change.

    If a watch's best path (or its cost) changed, mark it route_changed
    with a human-readable reason naming the trigger.
    """
    watches = db.query(RouteWatch).all()
    for w in watches:
        result, _ = compute_route(db, w.origin, w.destination, w.priority)
        if result is None:
            if w.last_path is not None:
                w.route_changed = True
                w.change_reason = f"{trigger}: no route is available anymore"
                w.last_path = None
                w.last_cost = None
                w.last_time_min = None
                w.updated_at = utcnow()
            continue
        new_path = json.dumps([n["id"] for n in result["path"]])
        if w.last_path is not None and new_path != w.last_path:
            w.route_changed = True
            w.change_reason = f"{trigger}: best route changed"
        elif w.last_cost is not None and abs(result["total_cost"] - w.last_cost) > 0.01:
            w.route_changed = True
            w.change_reason = f"{trigger}: route cost changed from {w.last_cost} to {result['total_cost']}"
        w.last_path = new_path
        w.last_cost = result["total_cost"]
        w.last_time_min = result["estimated_time_min"]
        w.updated_at = utcnow()
    db.commit()

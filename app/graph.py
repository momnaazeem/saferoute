"""Hand-written Dijkstra and A* over the road graph (heapq priority queue).

Cost model
----------
For a road with distance d and total incident penalty p (sum of the
configured penalties of its active incidents):

    cost = d * (1 + p)

A road with an active ROAD_CLOSURE incident is removed from the graph.
Estimated time for a road = (d / speed_limit) * 60 * (1 + p) minutes.

Priorities change the edge weight:
- SHORTEST: weight = distance (penalties ignored, closures still block)
- FASTEST:  weight = time with penalties
- SAFEST:   weight = distance * (1 + 3 * p)  (penalties weigh 3x)
"""
import heapq
import math

from .config import penalty_for

EARTH_R_KM = 6371.0
MAX_SPEED_KMH = 80.0  # used only to keep the A* heuristic admissible


def haversine_km(lat1, lng1, lat2, lng2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R_KM * math.asin(math.sqrt(a))


class Graph:
    """nodes: {id: Node}; roads: [Road]; incidents_by_road: {road_id: [Incident]}"""

    def __init__(self, nodes, roads, incidents_by_road, penalties, banned_road_ids=frozenset()):
        self.nodes = {n.id: n for n in nodes}
        self.penalties = penalties
        self.adj = {n.id: [] for n in nodes}
        self.road_info = {}  # road_id -> dict(distance, time, penalty, blocked, incidents)
        for road in roads:
            if road.id in banned_road_ids:
                continue
            active = incidents_by_road.get(road.id, [])
            blocked = any(i.type == "ROAD_CLOSURE" for i in active)
            penalty = sum(penalty_for(penalties, i.type, i.severity) for i in active if i.type != "ROAD_CLOSURE")
            base_time = (road.distance_km / road.speed_limit) * 60.0
            info = {
                "road": road,
                "penalty": penalty,
                "blocked": blocked,
                "distance": road.distance_km,
                "time": base_time * (1 + penalty),
                "incidents": active,
            }
            self.road_info[road.id] = info
            if blocked:
                continue
            self.adj[road.from_node].append((road.to_node, road))
            if road.bidirectional:
                self.adj[road.to_node].append((road.from_node, road))

    def weight(self, road, priority: str) -> float:
        info = self.road_info[road.id]
        if priority == "SHORTEST":
            return info["distance"]
        if priority == "SAFEST":
            return info["distance"] * (1 + 3 * info["penalty"])
        return info["time"]  # FASTEST

    def heuristic(self, node_id: str, dest_id: str, priority: str) -> float:
        a, b = self.nodes[node_id], self.nodes[dest_id]
        straight = haversine_km(a.lat, a.lng, b.lat, b.lng)
        if priority == "FASTEST":
            return (straight / MAX_SPEED_KMH) * 60.0
        return straight  # km; admissible for SHORTEST and SAFEST (penalty >= 0)

    def search(self, origin: str, destination: str, priority: str = "FASTEST", algorithm: str = "dijkstra"):
        """Returns (path_node_ids, path_roads) or None when no path exists."""
        if origin not in self.nodes or destination not in self.nodes:
            return None
        use_h = algorithm == "astar"
        dist = {origin: 0.0}
        prev = {}  # node -> (prev_node, road)
        start_est = self.heuristic(origin, destination, priority) if use_h else 0.0
        pq = [(start_est, origin)]
        settled = set()
        while pq:
            # The heap key is the f-cost (g + h). It must NOT be used as the
            # g-cost when relaxing edges — the true g-cost lives in `dist`.
            _, u = heapq.heappop(pq)
            if u in settled:
                continue
            settled.add(u)
            if u == destination:
                break
            d = dist[u]
            for v, road in self.adj.get(u, []):
                nd = d + self.weight(road, priority)
                if nd < dist.get(v, math.inf):
                    dist[v] = nd
                    prev[v] = (u, road)
                    est = nd + (self.heuristic(v, destination, priority) if use_h else 0.0)
                    heapq.heappush(pq, (est, v))
        if destination not in dist:
            return None
        path_nodes, path_roads = [destination], []
        cur = destination
        while cur != origin:
            p, road = prev[cur]
            path_roads.append(road)
            path_nodes.append(p)
            cur = p
        path_nodes.reverse()
        path_roads.reverse()
        return path_nodes, path_roads

    def summarize(self, path_nodes, path_roads):
        total_distance = 0.0
        total_cost = 0.0
        total_time = 0.0
        affecting = []
        seen_incidents = set()
        for road in path_roads:
            info = self.road_info[road.id]
            total_distance += info["distance"]
            total_cost += info["distance"] * (1 + info["penalty"])
            total_time += info["time"]
            for inc in info["incidents"]:
                if inc.id not in seen_incidents:
                    seen_incidents.add(inc.id)
                    affecting.append(inc)
        return {
            "total_distance_km": round(total_distance, 3),
            "total_cost": round(total_cost, 3),
            "estimated_time_min": round(total_time, 2),
            "incidents": affecting,
        }

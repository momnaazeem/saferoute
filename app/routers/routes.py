import json
import time
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..config import get_penalties, set_penalties
from ..database import get_db
from ..models import Incident, Node, RouteWatch
from ..schemas import PenaltiesIn, RouteRequest, WatchIn
from ..service import compute_route
from ..timeutil import utcnow

router = APIRouter(tags=["routes"])

PRIORITIES = ["FASTEST", "SAFEST", "SHORTEST"]
ALGORITHMS = ["dijkstra", "astar"]


def _validate(body: RouteRequest, algorithm: str):
    if body.priority not in PRIORITIES:
        raise HTTPException(status_code=400, detail=f"priority must be one of: {', '.join(PRIORITIES)}")
    if algorithm not in ALGORITHMS:
        raise HTTPException(status_code=400, detail=f"algorithm must be one of: {', '.join(ALGORITHMS)}")
    if body.origin == body.destination:
        raise HTTPException(status_code=400, detail="origin and destination are the same")


def _no_route(db, origin, destination):
    """404 with the closures that actually block the route: the closed roads
    crossing the cut between the nodes reachable from the origin and the
    rest of the network. Falls back to all active closures if none cross."""
    from ..service import build_graph

    graph = build_graph(db)
    reachable = {origin}
    stack = [origin]
    while stack:
        u = stack.pop()
        for v, _road in graph.adj.get(u, []):
            if v not in reachable:
                reachable.add(v)
                stack.append(v)
    blocking, all_closures = [], []
    for info in graph.road_info.values():
        if not info["blocked"]:
            continue
        road = info["road"]
        for inc in info["incidents"]:
            if inc.type != "ROAD_CLOSURE":
                continue
            entry = {"id": inc.id, "road_id": inc.road_id, "type": inc.type, "severity": inc.severity}
            all_closures.append(entry)
            if (road.from_node in reachable) != (road.to_node in reachable):
                blocking.append(entry)
    return HTTPException(
        status_code=404,
        detail={
            "error": "no_route_available",
            "origin": origin,
            "destination": destination,
            "message": "No route is available — every path is blocked.",
            "blocking_incidents": blocking or all_closures,
        },
    )


@router.post("/route")
def calculate_route(
    body: RouteRequest,
    algorithm: str = Query(default="dijkstra"),
    db: Session = Depends(get_db),
):
    _validate(body, algorithm)
    for node_id in (body.origin, body.destination):
        if not db.query(Node).filter(Node.id == node_id).first():
            raise HTTPException(status_code=404, detail=f"node '{node_id}' not found")
    start = time.perf_counter()
    result, _ = compute_route(db, body.origin, body.destination, body.priority, algorithm, alternatives_count=2)
    if result is None:
        raise _no_route(db, body.origin, body.destination)
    result["algorithm_used"] = algorithm
    result["computation_time_ms"] = round((time.perf_counter() - start) * 1000, 3)
    return result


@router.post("/route/subscribe", status_code=201)
def subscribe(body: WatchIn, db: Session = Depends(get_db)):
    _validate(RouteRequest(origin=body.origin, destination=body.destination, priority=body.priority), "dijkstra")
    for node_id in (body.origin, body.destination):
        if not db.query(Node).filter(Node.id == node_id).first():
            raise HTTPException(status_code=404, detail=f"node '{node_id}' not found")
    result, _ = compute_route(db, body.origin, body.destination, body.priority)
    if result is None:
        raise _no_route(db, body.origin, body.destination)
    watch = RouteWatch(
        origin=body.origin,
        destination=body.destination,
        priority=body.priority,
        last_path=json.dumps([n["id"] for n in result["path"]]),
        last_cost=result["total_cost"],
        last_time_min=result["estimated_time_min"],
        route_changed=False,
        change_reason=None,
        updated_at=utcnow(),
    )
    db.add(watch)
    db.commit()
    db.refresh(watch)
    return {"watch_id": watch.id, "current_recommendation": result, "route_changed": False, "reason": None}


@router.get("/route/watches/{watch_id}")
def get_watch(watch_id: int, db: Session = Depends(get_db)):
    watch = db.query(RouteWatch).filter(RouteWatch.id == watch_id).first()
    if not watch:
        raise HTTPException(status_code=404, detail="watch not found")
    result, _ = compute_route(db, watch.origin, watch.destination, watch.priority)
    changed = watch.route_changed
    reason = watch.change_reason
    # Changes that happen without any API write — an incident expiring, or
    # the penalty config changing — are caught by comparing the freshly
    # computed route against the stored baseline.
    if result is not None and watch.last_path is not None and not changed:
        current_path = json.dumps([n["id"] for n in result["path"]])
        if current_path != watch.last_path:
            changed = True
            reason = "Route changed since the last check (an incident expired or the network state changed)"
        elif watch.last_cost is not None and abs(result["total_cost"] - watch.last_cost) > 0.01:
            changed = True
            reason = "Route cost changed since the last check (an incident expired or penalties changed)"
    # Reading the watch acknowledges the change: store the fresh baseline.
    if result is not None:
        watch.last_path = json.dumps([n["id"] for n in result["path"]])
        watch.last_cost = result["total_cost"]
        watch.last_time_min = result["estimated_time_min"]
    watch.route_changed = False
    watch.change_reason = None
    watch.updated_at = utcnow()
    db.commit()
    return {
        "watch_id": watch.id,
        "origin": watch.origin,
        "destination": watch.destination,
        "priority": watch.priority,
        "route_changed": changed,
        "reason": reason,
        "current_recommendation": result,
    }


@router.get("/config/penalties")
def read_penalties(db: Session = Depends(get_db)):
    return {
        "penalties": get_penalties(db),
        "note": "cost = distance * (1 + penalty). ROAD_CLOSURE always removes the road and is not configurable.",
    }


@router.put("/config/penalties")
def update_penalties(body: PenaltiesIn, db: Session = Depends(get_db)):
    for inc_type, table in body.penalties.items():
        if inc_type == "ROAD_CLOSURE":
            raise HTTPException(status_code=400, detail="ROAD_CLOSURE is not configurable — a closed road is always removed")
        for sev, value in table.items():
            if sev not in ("1", "2", "3", "4", "5"):
                raise HTTPException(status_code=400, detail=f"severity keys must be '1'..'5', got '{sev}'")
            if value < 0:
                raise HTTPException(status_code=400, detail="penalties cannot be negative")
    merged = get_penalties(db)
    for inc_type, table in body.penalties.items():
        merged.setdefault(inc_type, {}).update({str(k): float(v) for k, v in table.items()})
    set_penalties(db, merged)
    return {"penalties": merged}

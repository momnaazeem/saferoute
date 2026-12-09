# SafeRoute — Emergency Route Intelligence Engine

**Problem (Cloud Forge AI Hackathon '26):** Emergency responders need routes that account for blocked roads and reported incidents, not only the shortest distance.

SafeRoute models a road network as a graph and returns the best route by **cost = distance × (1 + incident penalties)**. A road closure removes the road from the graph entirely. Routes are recomputed live on every request, so when an incident is reported, updated, resolved or expires, the recommendation changes with it.

Built with **Python + FastAPI**, **SQLite via SQLAlchemy**, and a **hand-written Dijkstra / A\*** (heapq priority queue — no routing library). Interactive API documentation is built in at **`/docs`** (Swagger).

---

## Approach

1. **Graph model.** Intersections are nodes (id, name, lat/lng), roads are edges (distance, speed limit, bidirectional flag). The repo ships a sample network of **Lahore: 25 places, 45 roads** (`data/seed.json`), auto-loaded on first startup; `POST /network/seed` resets to it at any time.
2. **Configurable incident penalties.** Each incident type/severity adds a cost fraction (defaults below). The table is readable and changeable at runtime via `GET/PUT /config/penalties` — no restart, no code change.
3. **Three priorities.** `FASTEST` minimises time (distance/speed, penalties included), `SHORTEST` minimises distance (penalties ignored, closures still block), `SAFEST` weighs penalties 3× so it prefers clean roads even if longer.
4. **Two algorithms.** Dijkstra by default; `?algorithm=astar` switches to A\* with a haversine heuristic. Both are implemented by hand in `app/graph.py`.
5. **Route watches.** `POST /route/subscribe` saves an origin→destination watch. Every incident create/update/resolve recomputes all watches; `GET /route/watches/{id}` returns the latest recommendation plus `route_changed: true/false` and a human-readable reason.
6. **Honest failure.** When no path exists, the API returns `404` with `{"error": "no_route_available", ..., "blocking_incidents": [...]}` instead of a fake route — and the blocking list contains only the closures that actually cut the route off (the closed roads crossing the reachable/unreachable boundary), not every closure in the city.
7. **Alternative routes.** Every `/route` response includes up to two alternative routes (recomputed with each road of the best route banned in turn), so a responder always has a plan B.

## Architecture

```mermaid
flowchart LR
    UI["Dashboard (static HTML/JS)<br/>Responder + Control Room"] --> API["FastAPI app"]
    API --> NET["/network — nodes & roads"]
    API --> INC["/incidents — report, update, resolve"]
    API --> RTE["/route — Dijkstra / A* + watches"]
    API --> CFG["/config/penalties"]
    NET --> DB[("SQLite via SQLAlchemy<br/>nodes · roads · incidents<br/>route_watches · penalty_config")]
    INC --> DB
    RTE --> DB
    CFG --> DB
    INC -->|"incident created / updated / resolved"| WATCH["Watch refresh:<br/>recompute all watches,<br/>set route_changed + reason"]
    WATCH --> DB
    RTE --> ENGINE["app/graph.py<br/>cost = distance x (1 + penalty)<br/>closure = road removed"]
    ENGINE --> DB
```

## The two interfaces

The dashboard at `/` has **two separate interfaces**, because two different people use this system:

- **Responder — "Find a route"**: picks origin, destination, priority and algorithm; gets the route drawn on the map, total time/distance/cost, which incidents affect it, and the computation time. Responders never report incidents.
- **Control Room — "Report incidents"**: reports an incident on a road (type, severity, note), sees all incidents, and resolves them when roads reopen. The control room never asks for routes.

The map is shared and read-only: closed roads are red and dashed, slowed roads are amber, the current route is highlighted. The dashboard is a thin client — the real product is the API below, documented at `/docs`.

## How to run

Requirements: **Python 3.11+**.

```bash
pip install -r requirements.txt
uvicorn app.main:app --port 8000
```

Open http://localhost:8000 for the dashboard and http://localhost:8000/docs for Swagger. The SQLite database (`saferoute.db`) is created and seeded automatically on first run.

With Docker:

```bash
docker compose up --build
```

Run the tests (19 tests — graph engine + API, including an all-pairs A\*-vs-Dijkstra regression test on the real seed network):

```bash
pytest
```

## API

| Method | Endpoint | What it does |
|---|---|---|
| GET | `/health` | Service check |
| GET | `/network` | Whole network (nodes + roads) |
| GET | `/network/nodes` · `/network/roads` | List nodes / roads |
| POST | `/network/nodes` · `/network/roads` | Add a node / road |
| POST | `/network/seed` | Reset everything and reload the sample network |
| POST | `/incidents` | Report an incident `{road_id, type, severity, description?, expires_at?}` |
| GET | `/incidents?status=&type=&road_id=` | List incidents with optional filters |
| GET | `/incidents/{id}` | One incident |
| PATCH | `/incidents/{id}` | Update severity / type / description / expiry |
| POST | `/incidents/{id}/resolve` | Mark resolved (409 if already resolved) |
| POST | `/route?algorithm=dijkstra\|astar` | Best route `{origin, destination, priority}` |
| POST | `/route/subscribe` | Save a route watch |
| GET | `/route/watches/{id}` | Latest recommendation + `route_changed` + reason |
| GET / PUT | `/config/penalties` | Read / update the penalty table |

Incident types: `ROAD_CLOSURE`, `ACCIDENT`, `OBSTRUCTION`, `FLOODING`, `CONSTRUCTION`. Severity 1–5.

## API test examples (cURL)

The same examples are also included as a ready-to-import **Postman collection**: `docs/saferoute.postman_collection.json`. Interactive Swagger docs are at `/docs`.

```bash
# 1. Fastest route, UET -> DHA Phase 5
curl -X POST "http://localhost:8000/route" -H 'Content-Type: application/json' \
  -d '{"origin": "uet", "destination": "dha5", "priority": "FASTEST"}'

# 2. Same route with A*
curl -X POST "http://localhost:8000/route?algorithm=astar" -H 'Content-Type: application/json' \
  -d '{"origin": "uet", "destination": "dha5", "priority": "FASTEST"}'

# 3. Report a closure on road 1 — routes change immediately
curl -X POST http://localhost:8000/incidents -H 'Content-Type: application/json' \
  -d '{"road_id": 1, "type": "ROAD_CLOSURE", "severity": 5, "description": "road blocked"}'

# 4. Watch a route, then read it back after incidents change
curl -X POST http://localhost:8000/route/subscribe -H 'Content-Type: application/json' \
  -d '{"origin": "uet", "destination": "dha5", "priority": "FASTEST"}'
curl http://localhost:8000/route/watches/1

# 5. Change a penalty at runtime (accidents at severity 3 now add +80%)
curl -X PUT http://localhost:8000/config/penalties -H 'Content-Type: application/json' \
  -d '{"penalties": {"ACCIDENT": {"3": 0.8}}}'
```

Example route response (shortened):

```json
{
  "origin": "uet", "destination": "dha5", "priority": "FASTEST",
  "path": [{"id": "uet", "name": "UET Lahore"}, {"id": "jail_road"}, {"id": "gulberg"}, {"id": "dha1"}, {"id": "dha5"}],
  "roads": [{"id": 1, "from": "uet", "to": "jail_road", "distance_km": 3.1}],
  "total_distance_km": 20.27, "total_cost": 20.27, "estimated_time_min": 27.14,
  "incidents_affecting_route": [], "algorithm_used": "dijkstra", "computation_time_ms": 0.42
}
```

## Cost model and design note

For a road with distance `d` and active incidents, `penalty` is the sum of the configured values for those incidents, and:

```
cost = d * (1 + penalty)          time = (d / speed_limit) * 60 * (1 + penalty)
```

Default penalties (fraction added): ACCIDENT sev3 **+0.50**, OBSTRUCTION sev3 **+0.30**, FLOODING sev3 **+0.80**, CONSTRUCTION sev3 **+0.25** — the full 1–5 table is in `app/config.py` and via `GET /config/penalties`. `ROAD_CLOSURE` is not a penalty: the road leaves the graph.

**Schema:** `nodes(id, name, lat, lng)` · `roads(id, from_node, to_node, distance_km, speed_limit, bidirectional)` · `incidents(id, road_id, type, severity, description, reported_at, expires_at, status, resolved_at)` · `route_watches(id, origin, destination, priority, last_path, last_cost, last_time_min, route_changed, change_reason, updated_at)` · `penalty_config(id, json)`.

**Expiry:** an incident whose `expires_at` has passed is ignored by the cost model automatically — no background job needed, because routes are computed from live state on every request.

**Concurrency:** writes go through SQLAlchemy sessions on SQLite transactions; incident resolution is a guarded state change (resolving twice returns `409`, never a double-apply). SQLite is single-writer by design — right for this scale; the same schema moves to PostgreSQL by changing `DATABASE_URL`.

## What was tested

- **Graph unit tests (9):** clear-road routing, closure forcing a detour, all-paths-blocked → no route, penalty stacking making a longer road faster, SHORTEST ignoring penalties but not closures, penalty table values, expired incidents filtered out — plus the **A\* regression test**: A\* vs Dijkstra on the real 25-node Lahore seed, every origin→destination pair × 3 priorities, with and without incidents; costs must match everywhere (this test exists because an early A\* version misused the heap f-cost as the g-cost — fixed, and now locked down by this test).
- **API tests (10):** seed loads 25 nodes/45 roads, route happy path, A\* via API, a closure changing the route, blocking every road into a destination → structured `no_route_available` 404 with blocking incidents, penalty config round-trip, watch detecting a change (and acknowledging it on read), **watch detecting an incident expiry with no API write in between**, alternative routes present and different from the main route, validation errors (400/404).
- **Live check:** server started fresh; `/`, `/docs`, `/health`, `/network` and `/route` all verified, including a route drawn through Gulberg → DHA.

## Honest limits

- The Lahore network is **sample data** with approximate road distances (straight-line × 1.3), loaded so judges can run the system immediately; a production deployment loads a real road network through the same API/seed format.
- Incident reports are trusted as entered by the control room; there is no reporter verification or live traffic feed in this prototype.
- A\* heuristic uses straight-line distance and a maximum speed of 80 km/h to stay admissible for the time objective.

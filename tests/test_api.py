"""API tests (FastAPI TestClient, throwaway SQLite file)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["DATABASE_URL"] = "sqlite:///./test_saferoute.db"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        c.post("/network/seed")  # clean, freshly seeded state
        yield c


def test_seed_loaded(client):
    net = client.get("/network").json()
    assert len(net["nodes"]) == 25
    assert len(net["roads"]) == 45


def test_route_ok(client):
    r = client.post("/route", json={"origin": "uet", "destination": "dha5", "priority": "FASTEST"})
    assert r.status_code == 200
    d = r.json()
    assert d["path"][0]["id"] == "uet"
    assert d["path"][-1]["id"] == "dha5"
    assert d["total_distance_km"] > 0
    assert d["algorithm_used"] == "dijkstra"
    assert "computation_time_ms" in d


def test_route_astar_same_endpoints(client):
    r = client.post("/route?algorithm=astar", json={"origin": "uet", "destination": "dha5"})
    assert r.status_code == 200
    assert r.json()["algorithm_used"] == "astar"


def test_incident_changes_route(client):
    before = client.post("/route", json={"origin": "uet", "destination": "dha5"}).json()
    road_id = before["roads"][0]["id"]
    inc = client.post("/incidents", json={"road_id": road_id, "type": "ROAD_CLOSURE", "severity": 5})
    assert inc.status_code == 201
    after = client.post("/route", json={"origin": "uet", "destination": "dha5"}).json()
    assert [n["id"] for n in after["path"]] != [n["id"] for n in before["path"]] or after["total_cost"] != before["total_cost"]
    assert road_id not in [r["id"] for r in after["roads"]]
    client.post(f"/incidents/{inc.json()['id']}/resolve")


def test_no_route_returns_structured_404(client):
    # Block every road touching the destination node.
    net = client.get("/network").json()
    dest_roads = [r["id"] for r in net["roads"] if r["from"] == "valencia" or r["to"] == "valencia"]
    ids = []
    for rid in dest_roads:
        ids.append(client.post("/incidents", json={"road_id": rid, "type": "ROAD_CLOSURE", "severity": 5}).json()["id"])
    r = client.post("/route", json={"origin": "uet", "destination": "valencia"})
    assert r.status_code == 404
    detail = r.json()["detail"]
    assert detail["error"] == "no_route_available"
    assert len(detail["blocking_incidents"]) >= len(dest_roads)
    for i in ids:
        client.post(f"/incidents/{i}/resolve")


def test_penalties_config_roundtrip(client):
    r = client.put("/config/penalties", json={"penalties": {"ACCIDENT": {"3": 2.0}}})
    assert r.status_code == 200
    assert r.json()["penalties"]["ACCIDENT"]["3"] == 2.0
    assert client.get("/config/penalties").json()["penalties"]["ACCIDENT"]["3"] == 2.0
    client.put("/config/penalties", json={"penalties": {"ACCIDENT": {"3": 0.5}}})  # restore


def test_watch_detects_change(client):
    w = client.post("/route/subscribe", json={"origin": "uet", "destination": "dha5", "priority": "FASTEST"})
    assert w.status_code == 201
    wid = w.json()["watch_id"]
    road_id = w.json()["current_recommendation"]["roads"][0]["id"]
    inc = client.post("/incidents", json={"road_id": road_id, "type": "ROAD_CLOSURE", "severity": 4}).json()
    got = client.get(f"/route/watches/{wid}").json()
    assert got["route_changed"] is True
    assert "Incident" in got["reason"]
    again = client.get(f"/route/watches/{wid}").json()
    assert again["route_changed"] is False  # acknowledged on first read
    client.post(f"/incidents/{inc['id']}/resolve")


def test_route_includes_alternatives(client):
    r = client.post("/route", json={"origin": "uet", "destination": "dha5", "priority": "FASTEST"})
    assert r.status_code == 200
    alts = r.json()["alternatives"]
    assert len(alts) >= 1
    main_path = [n["id"] for n in r.json()["path"]]
    for alt in alts:
        assert alt["path"] != main_path
        assert alt["path"][0] == "uet" and alt["path"][-1] == "dha5"


def test_watch_detects_incident_expiry(client):
    """An incident expiring (time passing, no API write) must still surface
    as route_changed on the next watch read."""
    from datetime import datetime, timedelta

    from app.database import SessionLocal
    from app.models import Incident

    w = client.post("/route/subscribe", json={"origin": "uet", "destination": "dha5", "priority": "FASTEST"}).json()
    wid = w["watch_id"]
    road_id = w["current_recommendation"]["roads"][0]["id"]
    inc = client.post(
        "/incidents",
        json={"road_id": road_id, "type": "ROAD_CLOSURE", "severity": 5, "expires_at": (datetime.utcnow() + timedelta(hours=2)).isoformat()},
    ).json()
    first = client.get(f"/route/watches/{wid}").json()  # acknowledges the closure change
    assert first["route_changed"] is True
    # Simulate time passing: the incident's expiry moves into the past,
    # directly in the DB — no API write, so no watch refresh runs.
    db = SessionLocal()
    row = db.query(Incident).filter(Incident.id == inc["id"]).first()
    row.expires_at = datetime.utcnow() - timedelta(minutes=1)
    db.commit()
    db.close()
    second = client.get(f"/route/watches/{wid}").json()
    assert second["route_changed"] is True
    assert "expired" in (second["reason"] or "")
    assert road_id in [r["id"] for r in second["current_recommendation"]["roads"]]  # road usable again
    client.post(f"/incidents/{inc['id']}/resolve")


def test_validation_errors(client):
    assert client.post("/route", json={"origin": "uet", "destination": "uet"}).status_code == 400
    assert client.post("/route", json={"origin": "nope", "destination": "uet"}).status_code == 404
    assert client.post("/incidents", json={"road_id": 99999, "type": "ACCIDENT"}).status_code == 404
    assert client.post("/incidents", json={"road_id": 1, "type": "METEOR"}).status_code == 400

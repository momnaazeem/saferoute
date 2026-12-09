import json
import os

from .models import Incident, Node, PenaltyConfig, Road, RouteWatch

SEED_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "seed.json")


def load_seed_file():
    with open(SEED_PATH) as f:
        return json.load(f)


def seed_database(db, reset: bool = False) -> dict:
    """Load the sample network from data/seed.json.

    With reset=True all existing data (network, incidents, watches,
    penalty config) is wiped first — this backs POST /network/seed.
    Without reset, seeding only happens when the nodes table is empty.
    """
    if reset:
        db.query(RouteWatch).delete()
        db.query(Incident).delete()
        db.query(Road).delete()
        db.query(Node).delete()
        db.query(PenaltyConfig).delete()
        db.commit()
    elif db.query(Node).count() > 0:
        return {"nodes": db.query(Node).count(), "roads": db.query(Road).count(), "seeded": False}

    data = load_seed_file()
    for n in data["nodes"]:
        db.add(Node(id=n["id"], name=n["name"], lat=n["lat"], lng=n["lng"]))
    db.flush()
    for r in data["roads"]:
        db.add(
            Road(
                from_node=r["from"],
                to_node=r["to"],
                distance_km=r["distance_km"],
                speed_limit=r.get("speed_limit", 40),
                bidirectional=r.get("bidirectional", True),
            )
        )
    db.commit()
    return {"nodes": len(data["nodes"]), "roads": len(data["roads"]), "seeded": True}

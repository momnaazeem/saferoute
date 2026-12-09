import json

from .models import PenaltyConfig

INCIDENT_TYPES = ["ROAD_CLOSURE", "ACCIDENT", "OBSTRUCTION", "FLOODING", "CONSTRUCTION"]

# Default penalty table: added cost fraction per incident type and severity.
# cost = distance * (1 + penalty). ROAD_CLOSURE is special: the road is
# removed from the graph entirely (infinite cost), so it has no table.
# Example from the defaults: an ACCIDENT at severity 3 adds +0.5 (50%).
DEFAULT_PENALTIES = {
    "ACCIDENT": {"1": 0.20, "2": 0.35, "3": 0.50, "4": 0.70, "5": 0.90},
    "OBSTRUCTION": {"1": 0.15, "2": 0.20, "3": 0.30, "4": 0.40, "5": 0.50},
    "FLOODING": {"1": 0.40, "2": 0.60, "3": 0.80, "4": 1.00, "5": 1.30},
    "CONSTRUCTION": {"1": 0.10, "2": 0.15, "3": 0.25, "4": 0.35, "5": 0.45},
}


def get_penalties(db) -> dict:
    row = db.query(PenaltyConfig).filter(PenaltyConfig.id == 1).first()
    if row is None:
        row = PenaltyConfig(id=1, json=json.dumps(DEFAULT_PENALTIES))
        db.add(row)
        db.commit()
    return json.loads(row.json)


def set_penalties(db, penalties: dict) -> dict:
    row = db.query(PenaltyConfig).filter(PenaltyConfig.id == 1).first()
    if row is None:
        row = PenaltyConfig(id=1, json=json.dumps(penalties))
        db.add(row)
    else:
        row.json = json.dumps(penalties)
    db.commit()
    return penalties


def penalty_for(penalties: dict, incident_type: str, severity: int) -> float:
    table = penalties.get(incident_type, {})
    return float(table.get(str(severity), table.get(severity, 0.0)))

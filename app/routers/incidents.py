from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..config import INCIDENT_TYPES
from ..timeutil import utcnow
from ..database import get_db
from ..models import Incident, Road
from ..schemas import IncidentIn, IncidentOut, IncidentUpdate
from ..service import refresh_watches

router = APIRouter(prefix="/incidents", tags=["incidents"])


@router.post("", response_model=IncidentOut, status_code=201)
def create_incident(body: IncidentIn, db: Session = Depends(get_db)):
    if body.type not in INCIDENT_TYPES:
        raise HTTPException(status_code=400, detail=f"type must be one of: {', '.join(INCIDENT_TYPES)}")
    if not db.query(Road).filter(Road.id == body.road_id).first():
        raise HTTPException(status_code=404, detail=f"road {body.road_id} not found")
    inc = Incident(
        road_id=body.road_id,
        type=body.type,
        severity=body.severity,
        description=body.description,
        reported_at=body.reported_at or utcnow(),
        expires_at=body.expires_at,
        status="ACTIVE",
    )
    db.add(inc)
    db.commit()
    db.refresh(inc)
    refresh_watches(db, f"Incident #{inc.id} ({inc.type}, severity {inc.severity}) reported on road {inc.road_id}")
    return inc


@router.get("", response_model=list[IncidentOut])
def list_incidents(
    status: Optional[str] = Query(default=None),
    type: Optional[str] = Query(default=None),
    road_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
):
    q = db.query(Incident)
    if status:
        q = q.filter(Incident.status == status)
    if type:
        q = q.filter(Incident.type == type)
    if road_id is not None:
        q = q.filter(Incident.road_id == road_id)
    return q.order_by(Incident.id.desc()).all()


@router.get("/{incident_id}", response_model=IncidentOut)
def get_incident(incident_id: int, db: Session = Depends(get_db)):
    inc = db.query(Incident).filter(Incident.id == incident_id).first()
    if not inc:
        raise HTTPException(status_code=404, detail="incident not found")
    return inc


@router.patch("/{incident_id}", response_model=IncidentOut)
def update_incident(incident_id: int, body: IncidentUpdate, db: Session = Depends(get_db)):
    inc = db.query(Incident).filter(Incident.id == incident_id).first()
    if not inc:
        raise HTTPException(status_code=404, detail="incident not found")
    if body.type is not None and body.type not in INCIDENT_TYPES:
        raise HTTPException(status_code=400, detail=f"type must be one of: {', '.join(INCIDENT_TYPES)}")
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(inc, field, value)
    db.commit()
    db.refresh(inc)
    if inc.status == "ACTIVE":
        refresh_watches(db, f"Incident #{inc.id} ({inc.type}) updated")
    return inc


@router.post("/{incident_id}/resolve", response_model=IncidentOut)
def resolve_incident(incident_id: int, db: Session = Depends(get_db)):
    inc = db.query(Incident).filter(Incident.id == incident_id).first()
    if not inc:
        raise HTTPException(status_code=404, detail="incident not found")
    if inc.status == "RESOLVED":
        raise HTTPException(status_code=409, detail="incident is already resolved")
    inc.status = "RESOLVED"
    inc.resolved_at = utcnow()
    db.commit()
    db.refresh(inc)
    refresh_watches(db, f"Incident #{inc.id} ({inc.type}) resolved")
    return inc

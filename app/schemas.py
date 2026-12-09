from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class NodeIn(BaseModel):
    id: str
    name: str
    lat: float
    lng: float


class NodeOut(NodeIn):
    pass


class RoadIn(BaseModel):
    from_node: str = Field(alias="from")
    to_node: str = Field(alias="to")
    distance_km: float
    speed_limit: float = 40.0
    bidirectional: bool = True

    model_config = {"populate_by_name": True}


class RoadOut(BaseModel):
    id: int
    from_node: str = Field(serialization_alias="from")
    to_node: str = Field(serialization_alias="to")
    distance_km: float
    speed_limit: float
    bidirectional: bool

    model_config = {"populate_by_name": True}


class IncidentIn(BaseModel):
    road_id: int
    type: str
    severity: int = Field(default=3, ge=1, le=5)
    description: Optional[str] = None
    reported_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None


class IncidentUpdate(BaseModel):
    severity: Optional[int] = Field(default=None, ge=1, le=5)
    description: Optional[str] = None
    expires_at: Optional[datetime] = None
    type: Optional[str] = None


class IncidentOut(BaseModel):
    id: int
    road_id: int
    type: str
    severity: int
    description: Optional[str]
    reported_at: datetime
    expires_at: Optional[datetime]
    status: str
    resolved_at: Optional[datetime]

    model_config = {"from_attributes": True}


class RouteRequest(BaseModel):
    origin: str
    destination: str
    priority: str = "FASTEST"  # FASTEST | SAFEST | SHORTEST


class WatchIn(BaseModel):
    origin: str
    destination: str
    priority: str = "FASTEST"


class PenaltiesIn(BaseModel):
    penalties: Dict[str, Dict[str, float]]

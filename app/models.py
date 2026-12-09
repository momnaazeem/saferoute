from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text

from .database import Base


class Node(Base):
    __tablename__ = "nodes"

    id = Column(String, primary_key=True)  # e.g. "gulberg"
    name = Column(String, nullable=False)
    lat = Column(Float, nullable=False)
    lng = Column(Float, nullable=False)


class Road(Base):
    __tablename__ = "roads"

    id = Column(Integer, primary_key=True, autoincrement=True)
    from_node = Column(String, ForeignKey("nodes.id"), nullable=False)
    to_node = Column(String, ForeignKey("nodes.id"), nullable=False)
    distance_km = Column(Float, nullable=False)
    speed_limit = Column(Float, nullable=False, default=40.0)  # km/h
    bidirectional = Column(Boolean, nullable=False, default=True)


class Incident(Base):
    __tablename__ = "incidents"

    id = Column(Integer, primary_key=True, autoincrement=True)
    road_id = Column(Integer, ForeignKey("roads.id"), nullable=False)
    type = Column(String, nullable=False)  # ROAD_CLOSURE | ACCIDENT | OBSTRUCTION | FLOODING | CONSTRUCTION
    severity = Column(Integer, nullable=False, default=3)  # 1..5
    description = Column(Text, nullable=True)
    reported_at = Column(DateTime, nullable=False)
    expires_at = Column(DateTime, nullable=True)
    status = Column(String, nullable=False, default="ACTIVE")  # ACTIVE | RESOLVED
    resolved_at = Column(DateTime, nullable=True)


class PenaltyConfig(Base):
    """Single-row table holding the penalty table as JSON."""

    __tablename__ = "penalty_config"

    id = Column(Integer, primary_key=True)
    json = Column(Text, nullable=False)


class RouteWatch(Base):
    """A saved origin->destination subscription.

    Stores the last computed recommendation so incident changes can be
    detected and reported with `route_changed` + a human-readable reason.
    """

    __tablename__ = "route_watches"

    id = Column(Integer, primary_key=True, autoincrement=True)
    origin = Column(String, nullable=False)
    destination = Column(String, nullable=False)
    priority = Column(String, nullable=False, default="FASTEST")
    last_path = Column(Text, nullable=True)  # JSON list of node ids
    last_cost = Column(Float, nullable=True)
    last_time_min = Column(Float, nullable=True)
    route_changed = Column(Boolean, nullable=False, default=False)
    change_reason = Column(Text, nullable=True)
    updated_at = Column(DateTime, nullable=False)

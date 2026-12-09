from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Node, Road
from ..schemas import NodeIn, NodeOut, RoadIn, RoadOut
from ..seed import seed_database

router = APIRouter(prefix="/network", tags=["network"])


def road_out(road: Road) -> dict:
    return {
        "id": road.id,
        "from": road.from_node,
        "to": road.to_node,
        "distance_km": road.distance_km,
        "speed_limit": road.speed_limit,
        "bidirectional": road.bidirectional,
    }


@router.get("")
def get_network(db: Session = Depends(get_db)):
    nodes = db.query(Node).all()
    roads = db.query(Road).all()
    return {
        "nodes": [NodeOut.model_validate(n, from_attributes=True).model_dump() for n in nodes],
        "roads": [road_out(r) for r in roads],
    }


@router.get("/nodes", response_model=list[NodeOut])
def get_nodes(db: Session = Depends(get_db)):
    return db.query(Node).all()


@router.post("/nodes", response_model=NodeOut, status_code=201)
def create_node(body: NodeIn, db: Session = Depends(get_db)):
    if db.query(Node).filter(Node.id == body.id).first():
        raise HTTPException(status_code=409, detail=f"node '{body.id}' already exists")
    node = Node(**body.model_dump())
    db.add(node)
    db.commit()
    db.refresh(node)
    return node


@router.get("/roads")
def get_roads(db: Session = Depends(get_db)):
    return [road_out(r) for r in db.query(Road).all()]


@router.post("/roads", status_code=201)
def create_road(body: RoadIn, db: Session = Depends(get_db)):
    for node_id in (body.from_node, body.to_node):
        if not db.query(Node).filter(Node.id == node_id).first():
            raise HTTPException(status_code=404, detail=f"node '{node_id}' not found")
    if body.from_node == body.to_node:
        raise HTTPException(status_code=400, detail="a road cannot connect a node to itself")
    road = Road(
        from_node=body.from_node,
        to_node=body.to_node,
        distance_km=body.distance_km,
        speed_limit=body.speed_limit,
        bidirectional=body.bidirectional,
    )
    db.add(road)
    db.commit()
    db.refresh(road)
    return road_out(road)


@router.post("/seed")
def reseed(db: Session = Depends(get_db)):
    counts = seed_database(db, reset=True)
    return {"seeded": True, **counts}

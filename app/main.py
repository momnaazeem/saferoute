import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .database import Base, SessionLocal, engine
from .routers import incidents, network, routes
from .seed import seed_database

Base.metadata.create_all(bind=engine)


@asynccontextmanager
async def lifespan(app):
    db = SessionLocal()
    try:
        seed_database(db)  # auto-load sample network on first run
    finally:
        db.close()
    yield


app = FastAPI(
    title="SafeRoute — Emergency Route Intelligence Engine",
    description=(
        "Routes that account for blocked roads and reported incidents, "
        "not only the shortest distance. Interactive API docs at /docs."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/health", tags=["meta"])
def health():
    return {"ok": True, "service": "SafeRoute"}


app.include_router(network.router)
app.include_router(incidents.router)
app.include_router(routes.router)

STATIC_DIR = os.path.join(os.path.dirname(__file__), "..", "static")


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

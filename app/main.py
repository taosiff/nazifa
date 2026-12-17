"""CampusSphere FastAPI Application Entry Point (All 7 Modules / 56 Features)."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.core.config import APP_NAME, APP_VERSION
from app.core.database import Base, SessionLocal, engine
from app.routers import auth, exams, facilities, governance, rentals, transit, tutoring
from app.seed import seed_database

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_database(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title=f"{APP_NAME} API",
    version=APP_VERSION,
    description=(
        "Smart Campus Logistics, Academic & Student Services Platform — "
        "Implementing all 56 features across 7 integrated domain modules."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register all 7 Domain Routers
app.include_router(auth.router)
app.include_router(rentals.router)
app.include_router(tutoring.router)
app.include_router(exams.router)
app.include_router(facilities.router)
app.include_router(transit.router)
app.include_router(governance.router)


@app.get("/api/health", tags=["System"])
def health_check():
    return {
        "status": "ok",
        "service": APP_NAME,
        "version": APP_VERSION,
        "modules": 7,
        "features_implemented": 56,
    }


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_spa():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return {"message": f"{APP_NAME} API is running. Visit /docs for interactive API documentation."}

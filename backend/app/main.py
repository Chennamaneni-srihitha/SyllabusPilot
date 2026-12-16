from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db, init_db
from app.routers import (
    analytics,
    auth,
    courses,
    rooms,
    schedule,
    semesters,
    syllabus,
    tasks,
    topics,
    users,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Run one-time startup initialization before serving requests."""
    init_db()
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.4.0",
    lifespan=lifespan,
)

# Allow the React (Vite) dev server origin to call this API from the browser.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(semesters.router)
app.include_router(courses.router)
app.include_router(topics.router)
app.include_router(syllabus.router)
app.include_router(tasks.router)
app.include_router(schedule.router)
app.include_router(analytics.router)
app.include_router(rooms.router)


@app.get("/api/health")
def health_check(db: Session = Depends(get_db)):
    """Verify the FastAPI server and SQLite database connection are healthy."""
    try:
        db.execute(text("SELECT 1;")).scalar_one()
        fk_enabled = bool(db.execute(text("PRAGMA foreign_keys;")).scalar_one())
        journal_mode = str(db.execute(text("PRAGMA journal_mode;")).scalar_one())
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database health check failed: {exc}",
        ) from exc

    return {
        "status": "ok",
        "app": settings.app_name,
        "database": "connected",
        "sqlite_foreign_keys": fk_enabled,
        "sqlite_journal_mode": journal_mode,
    }

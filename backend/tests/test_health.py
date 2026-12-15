import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.database import _build_engine, get_db, init_db
from app.main import app


@pytest.fixture()
def client(tmp_path):
    """Provide a FastAPI TestClient backed by an isolated temporary SQLite file."""
    db_file = tmp_path / "test_syllabus_pilot.db"
    test_engine = _build_engine(f"sqlite:///{db_file}")
    init_db(test_engine)

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client, test_engine

    app.dependency_overrides.clear()
    test_engine.dispose()


def test_health_endpoint_returns_ok_and_sqlite_status(client):
    test_client, _ = client
    response = test_client.get("/api/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["app"] == settings.app_name
    assert data["database"] == "connected"
    assert data["sqlite_foreign_keys"] is True
    assert data["sqlite_journal_mode"] == "wal"


def test_foreign_keys_enabled_on_every_connection(client):
    _, test_engine = client

    with test_engine.connect() as conn_one:
        fk_one = conn_one.execute(text("PRAGMA foreign_keys;")).scalar_one()

    with test_engine.connect() as conn_two:
        fk_two = conn_two.execute(text("PRAGMA foreign_keys;")).scalar_one()

    assert fk_one == 1
    assert fk_two == 1


def test_cors_allows_configured_frontend_origin(client):
    test_client, _ = client
    response = test_client.get(
        "/api/health",
        headers={"Origin": settings.frontend_url},
    )

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == settings.frontend_url


def test_cors_exposes_content_disposition_header(client):
    test_client, _ = client
    response = test_client.get(
        "/api/health",
        headers={"Origin": settings.frontend_url},
    )

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == settings.frontend_url
    assert response.headers.get("access-control-allow-credentials") == "true"
    exposed_headers = [
        h.strip().lower()
        for h in response.headers.get("access-control-expose-headers", "").split(",")
        if h.strip()
    ]
    assert "content-disposition" in exposed_headers

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.database import _build_engine, get_db, init_db
from app.main import app
from app.models.user import User
from app.utils.security import create_access_token, google_id_token


@pytest.fixture()
def auth_client(tmp_path):
    """Provide an isolated TestClient and direct Session factory for auth tests."""
    db_file = tmp_path / "test_auth.db"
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

    with TestClient(app) as client:
        yield client, TestingSessionLocal

    app.dependency_overrides.clear()
    test_engine.dispose()


def test_register_hashes_password_and_returns_jwt(auth_client):
    client, SessionLocal = auth_client

    response = client.post(
        "/api/auth/register",
        json={
            "name": "Ada Lovelace",
            "email": "Ada@College.edu",
            "password": "StrongPassword123",
        },
    )

    assert response.status_code == 201
    data = response.json()
    assert data["token_type"] == "bearer"
    assert isinstance(data["access_token"], str) and len(data["access_token"]) > 20
    assert data["user"]["email"] == "ada@college.edu"
    assert data["user"]["name"] == "Ada Lovelace"
    assert "hashed_password" not in data["user"]

    with SessionLocal() as db:
        saved_user = db.query(User).filter(User.email == "ada@college.edu").first()
        assert saved_user is not None
        assert saved_user.hashed_password is not None
        assert saved_user.hashed_password != "StrongPassword123"
        assert saved_user.hashed_password.startswith("$2")


def test_register_duplicate_email_returns_409(auth_client):
    client, _ = auth_client
    payload = {
        "name": "Student One",
        "email": "dup@college.edu",
        "password": "Password1234",
    }

    first = client.post("/api/auth/register", json=payload)
    second = client.post("/api/auth/register", json=payload)

    assert first.status_code == 201
    assert second.status_code == 409


def test_login_success_and_generic_error_on_bad_credentials(auth_client):
    client, _ = auth_client
    client.post(
        "/api/auth/register",
        json={
            "name": "Grace Hopper",
            "email": "grace@college.edu",
            "password": "Compiler1234",
        },
    )

    ok_resp = client.post(
        "/api/auth/login",
        json={"email": "GRACE@college.edu", "password": "Compiler1234"},
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["user"]["email"] == "grace@college.edu"

    wrong_pw = client.post(
        "/api/auth/login",
        json={"email": "grace@college.edu", "password": "WrongPassword"},
    )
    wrong_email = client.post(
        "/api/auth/login",
        json={"email": "nobody@college.edu", "password": "Compiler1234"},
    )

    assert wrong_pw.status_code == 401
    assert wrong_email.status_code == 401
    assert wrong_pw.json()["detail"] == wrong_email.json()["detail"]


def test_protected_route_rejects_missing_tampered_and_expired_tokens(auth_client):
    client, _ = auth_client
    reg = client.post(
        "/api/auth/register",
        json={
            "name": "Alan Turing",
            "email": "alan@college.edu",
            "password": "EnigmaPassword9",
        },
    )
    token = reg.json()["access_token"]
    user_id = reg.json()["user"]["id"]

    # Valid token succeeds
    me_ok = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_ok.status_code == 200
    assert me_ok.json()["email"] == "alan@college.edu"

    # Missing token fails
    me_missing = client.get("/api/auth/me")
    assert me_missing.status_code == 401

    # Tampered signature fails
    tampered_token = token[:-4] + "abcd"
    me_tampered = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {tampered_token}"},
    )
    assert me_tampered.status_code == 401

    # Expired token fails
    expired_token = create_access_token(user_id, expires_delta=timedelta(minutes=-5))
    me_expired = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert me_expired.status_code == 401


def test_preferences_update_isolated_per_user(auth_client):
    client, _ = auth_client

    user_a = client.post(
        "/api/auth/register",
        json={
            "name": "Student A",
            "email": "a@college.edu",
            "password": "PasswordA123",
        },
    ).json()

    user_b = client.post(
        "/api/auth/register",
        json={
            "name": "Student B",
            "email": "b@college.edu",
            "password": "PasswordB123",
        },
    ).json()

    patch_a = client.patch(
        "/api/users/me/preferences",
        headers={"Authorization": f"Bearer {user_a['access_token']}"},
        json={
            "weekday_max_minutes": 240,
            "weekend_max_minutes": 360,
            "default_session_minutes": 45,
            "timezone": "America/New_York",
        },
    )
    assert patch_a.status_code == 200
    assert patch_a.json()["weekday_max_minutes"] == 240
    assert patch_a.json()["timezone"] == "America/New_York"

    # Student B's preferences remain untouched
    me_b = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {user_b['access_token']}"},
    )
    assert me_b.status_code == 200
    assert me_b.json()["weekday_max_minutes"] == 180
    assert me_b.json()["timezone"] == "UTC"


def test_google_signin_creates_new_user_and_returns_jwt(auth_client, monkeypatch):
    client, SessionLocal = auth_client
    monkeypatch.setattr(settings, "google_client_id", "test-google-client-id")
    monkeypatch.setattr(
        google_id_token,
        "verify_oauth2_token",
        lambda token, req, aud: {
            "sub": "google-sub-123",
            "email": "Maya@Gmail.com",
            "email_verified": True,
            "name": "Maya Lin",
            "aud": aud,
        },
    )

    response = client.post("/api/auth/google", json={"id_token": "valid.google.id.token"})

    assert response.status_code == 200
    data = response.json()
    assert data["token_type"] == "bearer"
    assert data["user"]["email"] == "maya@gmail.com"
    assert data["user"]["name"] == "Maya Lin"
    assert data["user"]["auth_provider"] == "google"

    # Returned SyllabusPilot JWT works on protected routes
    me_resp = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {data['access_token']}"},
    )
    assert me_resp.status_code == 200

    # Google-only user has no password and password login fails safely with 401
    with SessionLocal() as db:
        saved = db.query(User).filter(User.email == "maya@gmail.com").first()
        assert saved is not None
        assert saved.hashed_password is None
        assert saved.google_sub == "google-sub-123"

    pw_login = client.post(
        "/api/auth/login",
        json={"email": "maya@gmail.com", "password": "any-password"},
    )
    assert pw_login.status_code == 401


def test_google_signin_links_existing_local_account_preserving_data(auth_client, monkeypatch):
    client, _ = auth_client

    reg = client.post(
        "/api/auth/register",
        json={
            "name": "Sam Lee",
            "email": "sam@college.edu",
            "password": "SamPassword123",
        },
    ).json()

    client.patch(
        "/api/users/me/preferences",
        headers={"Authorization": f"Bearer {reg['access_token']}"},
        json={"weekday_max_minutes": 300},
    )

    monkeypatch.setattr(settings, "google_client_id", "test-google-client-id")
    monkeypatch.setattr(
        google_id_token,
        "verify_oauth2_token",
        lambda token, req, aud: {
            "sub": "google-sub-sam",
            "email": "sam@college.edu",
            "email_verified": True,
            "name": "Sam Lee",
        },
    )

    google_resp = client.post(
        "/api/auth/google",
        json={"id_token": "valid.google.id.token"},
    )
    assert google_resp.status_code == 200
    g_data = google_resp.json()
    assert g_data["user"]["id"] == reg["user"]["id"]
    assert g_data["user"]["auth_provider"] == "both"
    assert g_data["user"]["weekday_max_minutes"] == 300

    # Original email/password login still works after linking
    pw_resp = client.post(
        "/api/auth/login",
        json={"email": "sam@college.edu", "password": "SamPassword123"},
    )
    assert pw_resp.status_code == 200


def test_google_signin_rejects_unverified_email_and_invalid_tokens(auth_client, monkeypatch):
    client, _ = auth_client
    monkeypatch.setattr(settings, "google_client_id", "test-google-client-id")

    monkeypatch.setattr(
        google_id_token,
        "verify_oauth2_token",
        lambda token, req, aud: {
            "sub": "google-sub-unverified",
            "email": "unverified@gmail.com",
            "email_verified": False,
        },
    )
    unverified_resp = client.post(
        "/api/auth/google",
        json={"id_token": "unverified.google.token"},
    )
    assert unverified_resp.status_code == 401

    def raise_invalid(*_args, **_kwargs):
        raise ValueError("Invalid token audience")

    monkeypatch.setattr(google_id_token, "verify_oauth2_token", raise_invalid)
    invalid_resp = client.post(
        "/api/auth/google",
        json={"id_token": "invalid.google.token"},
    )
    assert invalid_resp.status_code == 401


def test_google_signin_rejects_mismatched_google_sub_on_same_email(auth_client, monkeypatch):
    client, _ = auth_client
    monkeypatch.setattr(settings, "google_client_id", "test-google-client-id")

    monkeypatch.setattr(
        google_id_token,
        "verify_oauth2_token",
        lambda token, req, aud: {
            "sub": "original-sub-1",
            "email": "alex@gmail.com",
            "email_verified": True,
            "name": "Alex",
        },
    )
    first = client.post("/api/auth/google", json={"id_token": "token.first.user"})
    assert first.status_code == 200

    monkeypatch.setattr(
        google_id_token,
        "verify_oauth2_token",
        lambda token, req, aud: {
            "sub": "different-sub-2",
            "email": "alex@gmail.com",
            "email_verified": True,
            "name": "Imp",
        },
    )
    second = client.post("/api/auth/google", json={"id_token": "token.second.user"})
    assert second.status_code == 409


def test_google_signin_returns_503_when_not_configured(auth_client, monkeypatch):
    client, _ = auth_client
    monkeypatch.setattr(settings, "google_client_id", "")

    resp = client.post("/api/auth/google", json={"id_token": "some.google.token"})
    assert resp.status_code == 503


def test_preferences_validate_iana_timezone_and_preserve_other_fields(auth_client):
    client, _ = auth_client
    reg = client.post(
        "/api/auth/register",
        json={
            "name": "Priya Nair",
            "email": "priya@college.edu",
            "password": "Password123!",
        },
    ).json()
    headers = {"Authorization": f"Bearer {reg['access_token']}"}

    # Set initial preferences
    init_resp = client.patch(
        "/api/users/me/preferences",
        headers=headers,
        json={"weekday_max_minutes": 210, "default_session_minutes": 45},
    )
    assert init_resp.status_code == 200

    # Valid IANA timezone updates without resetting other saved preferences
    tz_resp = client.patch(
        "/api/users/me/preferences",
        headers=headers,
        json={"timezone": "Asia/Kolkata"},
    )
    assert tz_resp.status_code == 200
    assert tz_resp.json()["timezone"] == "Asia/Kolkata"
    assert tz_resp.json()["weekday_max_minutes"] == 210
    assert tz_resp.json()["default_session_minutes"] == 45

    # Invalid timezone identifiers are rejected with 422
    for bad_tz in ("Mars/Olympus", "Invalid_Zone", "   "):
        bad_resp = client.patch(
            "/api/users/me/preferences",
            headers=headers,
            json={"timezone": bad_tz},
        )
        assert bad_resp.status_code == 422


def test_asia_calcutta_normalizes_to_asia_kolkata_and_resolves_identically(auth_client):
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    client, SessionLocal = auth_client
    reg = client.post(
        "/api/auth/register",
        json={
            "name": "Rohan Verma",
            "email": "rohan@college.edu",
            "password": "Password123!",
        },
    ).json()
    headers = {"Authorization": f"Bearer {reg['access_token']}"}

    # Both identifiers resolve to the exact same offset in Python ZoneInfo
    sample = datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc)
    assert sample.astimezone(ZoneInfo("Asia/Calcutta")).utcoffset() == sample.astimezone(
        ZoneInfo("Asia/Kolkata")
    ).utcoffset()

    # Sending Asia/Calcutta in PATCH normalizes to Asia/Kolkata
    patch_resp = client.patch(
        "/api/users/me/preferences",
        headers=headers,
        json={"timezone": "Asia/Calcutta", "weekday_max_minutes": 225},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["timezone"] == "Asia/Kolkata"
    assert patch_resp.json()["weekday_max_minutes"] == 225

    # Existing DB row containing Asia/Calcutta normalizes safely on output too
    with SessionLocal() as db:
        user_row = db.query(User).filter(User.id == reg["user"]["id"]).first()
        user_row.timezone = "Asia/Calcutta"
        db.add(user_row)
        db.commit()

    me_resp = client.get("/api/auth/me", headers=headers)
    assert me_resp.status_code == 200
    assert me_resp.json()["timezone"] == "Asia/Kolkata"
    assert me_resp.json()["weekday_max_minutes"] == 225


def test_scheduling_preferences_defaults_validation_and_null_rejection(auth_client):
    client, _ = auth_client
    reg = client.post(
        "/api/auth/register",
        json={
            "name": "Scheduling Student",
            "email": "schedprefs@college.edu",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201
    reg_user = reg.json()["user"]
    assert reg_user["weekday_start_hour"] == 18
    assert reg_user["weekend_start_hour"] == 10
    assert reg_user["default_break_minutes"] == 10
    assert reg_user["default_horizon_days"] == 21

    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # Partial update preserves other preferences and persists all 4 new fields.
    update_resp = client.patch(
        "/api/users/me/preferences",
        headers=headers,
        json={
            "weekday_start_hour": 8,
            "weekend_start_hour": 11,
            "default_break_minutes": 15,
            "default_horizon_days": 14,
        },
    )
    assert update_resp.status_code == 200
    updated = update_resp.json()
    assert updated["weekday_start_hour"] == 8
    assert updated["weekend_start_hour"] == 11
    assert updated["default_break_minutes"] == 15
    assert updated["default_horizon_days"] == 14
    assert updated["weekday_max_minutes"] == 180
    assert updated["default_session_minutes"] == 50

    me_resp = client.get("/api/auth/me", headers=headers)
    assert me_resp.status_code == 200
    assert me_resp.json()["weekday_start_hour"] == 8
    assert me_resp.json()["default_horizon_days"] == 14

    # Reject explicit null values and out-of-range values.
    invalid_payloads = [
        {"weekday_start_hour": None},
        {"weekend_start_hour": None},
        {"default_break_minutes": None},
        {"default_horizon_days": None},
        {"weekday_start_hour": -1},
        {"weekday_start_hour": 24},
        {"weekend_start_hour": -1},
        {"weekend_start_hour": 24},
        {"default_break_minutes": -1},
        {"default_break_minutes": 31},
        {"default_horizon_days": 0},
        {"default_horizon_days": 61},
    ]
    for bad_payload in invalid_payloads:
        bad_resp = client.patch(
            "/api/users/me/preferences",
            headers=headers,
            json=bad_payload,
        )
        assert bad_resp.status_code == 422, f"Expected 422 for {bad_payload}"

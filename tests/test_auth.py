
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.security import hash_refresh_token
from app.models.refresh_token import RefreshToken
from app.models.user import User


def test_register_user(client):
    response = client.post(
        "/auth/register",
        json={
            "email": "newuser@example.com",
            "password": "Test123456!"
        }
    )

    assert response.status_code == 201
    assert response.json()["email"] == "newuser@example.com"
    assert "password" not in response.json()
    assert "hashed_password" not in response.json()


def test_register_user_duplicate_email(client):
    user_data = {
        "email": "duplicate@example.com",
        "password": "Test123456!"
    }

    first_response = client.post("/auth/register", json=user_data)
    second_response = client.post("/auth/register", json=user_data)

    assert first_response.status_code == 201
    assert second_response.status_code == 400


def test_register_user_password_too_short(client):
    response = client.post(
        "/auth/register",
        json={
            "email": "shortpass@example.com",
            "password": "123"
        }
    )

    assert response.status_code == 422


def test_login_user(client, db_session):
    register_response = client.post(
        "/auth/register",
        json={
            "email": "login@example.com",
            "password": "Test123456!"
        }
    )

    user_id = register_response.json()["id"]

    response = client.post(
        "/auth/login",
        json={
            "email": "login@example.com",
            "password": "Test123456!"
        }
    )

    assert response.status_code == 200
    assert response.json()["access_token"]
    assert response.json()["user"]["email"] == "login@example.com"
    assert "id" in response.json()["user"]
    assert response.json()["refresh_token"]
    assert response.json()["token_type"] == "bearer"

    result = db_session.execute(
        select(RefreshToken).where(
            RefreshToken.user_id == user_id
        )
    )

    saved_token = result.scalar_one_or_none()

    assert saved_token is not None
    assert saved_token.token_hash == hash_refresh_token(
        response.json()["refresh_token"]
    )
    assert saved_token.token_hash != response.json()["refresh_token"]


def test_login_user_wrong_password(client):
    client.post(
        "/auth/register",
        json={
            "email": "wrongpass@example.com",
            "password": "Test123456!"
        }
    )

    response = client.post(
        "/auth/login",
        json={
            "email": "wrongpass@example.com",
            "password": "wrongPassword123!"
        }
    )

    assert response.status_code == 401


def test_refresh_token_success(client, db_session):
    client.post(
        "/auth/register",
        json={
            "email": "test@example.com",
            "password": "SecurePass123"
        }
    )

    response = client.post(
        "/auth/login",
        json={
            "email": "test@example.com",
            "password": "SecurePass123"
        }
    )

    refresh_token = response.json()["refresh_token"]

    refresh_response = client.post(
        "/auth/refresh",
        json={
            "refresh_token": refresh_token
        }
    )

    assert refresh_response.status_code == 200
    assert refresh_response.json()["access_token"]
    assert refresh_response.json()["refresh_token"]
    assert refresh_response.json()["refresh_token"] != refresh_token

    result = db_session.execute(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_refresh_token(refresh_token)
        )
    )

    old_token = result.scalar_one_or_none()

    assert old_token is not None
    assert old_token.revoked_at is not None

    new_refresh_token = refresh_response.json()["refresh_token"]

    result = db_session.execute(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_refresh_token(new_refresh_token)
        )
    )

    new_token = result.scalar_one_or_none()

    assert new_token is not None
    assert new_token.revoked_at is None


def test_refresh_token_invalid(client):
    response = client.post(
        "/auth/refresh",
        json={
            "refresh_token": "invalid-token"
        }
    )

    assert response.status_code == 401


def test_refresh_token_missing(client):
    response = client.post(
        "/auth/refresh",
        json={}
    )

    assert response.status_code == 422


def test_refresh_token_expired(client, db_session):
    client.post(
        "/auth/register",
        json={
            "email": "test@example.com",
            "password": "SecurePass123"
        }
    )

    response = client.post(
        "/auth/login",
        json={
            "email": "test@example.com",
            "password": "SecurePass123"
        }
    )

    refresh_token = response.json()["refresh_token"]

    result = db_session.execute(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_refresh_token(refresh_token)
        )
    )

    saved_token = result.scalar_one()
    saved_token.expires_at = datetime.now(timezone.utc) - timedelta(days=1)

    db_session.flush()

    refresh_response = client.post(
        "/auth/refresh",
        json={
            "refresh_token": refresh_token
        }
    )

    assert refresh_response.status_code == 401


def test_refresh_token_revoked(client, db_session):
    client.post(
        "/auth/register",
        json={
            "email": "test@example.com",
            "password": "SecurePass123"
        }
    )

    response = client.post(
        "/auth/login",
        json={
            "email": "test@example.com",
            "password": "SecurePass123"
        }
    )

    refresh_token = response.json()["refresh_token"]

    result = db_session.execute(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_refresh_token(refresh_token)
        )
    )

    saved_token = result.scalar_one()
    saved_token.revoked_at = datetime.now(timezone.utc)

    db_session.flush()

    refresh_response = client.post(
        "/auth/refresh",
        json={
            "refresh_token": refresh_token
        }
    )

    assert refresh_response.status_code == 401


def test_refresh_token_inactive_user(client, db_session):
    register_response = client.post(
        "/auth/register",
        json={
            "email": "inactive@example.com",
            "password": "SecurePass123"
        }
    )

    user_id = register_response.json()["id"]

    login_response = client.post(
        "/auth/login",
        json={
            "email": "inactive@example.com",
            "password": "SecurePass123"
        }
    )

    assert login_response.status_code == 200

    refresh_token = login_response.json()["refresh_token"]

    result = db_session.execute(
        select(User).where(User.id == user_id)
    )

    user = result.scalar_one()
    user.is_active = False

    db_session.flush()

    refresh_response = client.post(
        "/auth/refresh",
        json={
            "refresh_token": refresh_token
        }
    )

    assert refresh_response.status_code == 401

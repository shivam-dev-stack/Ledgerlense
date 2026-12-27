import base64
import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.clerk import ClerkJWKSClient, get_jwks_client
from app.core.config import Settings, get_settings, validate_startup_configuration
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.user import User

TEST_ISSUER = "https://clerk.ledgerlens.example"
TEST_JWKS_URL = "https://clerk.ledgerlens.example/.well-known/jwks.json"
TEST_ORIGIN = "http://localhost:3000"


def _b64uint(value: int) -> str:
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _generate_rsa_keypair(kid: str) -> tuple[rsa.RSAPrivateKey, dict[str, Any]]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_numbers = private_key.public_key().public_numbers()
    jwk = {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "kid": kid,
        "n": _b64uint(public_numbers.n),
        "e": _b64uint(public_numbers.e),
    }
    return private_key, jwk


def _sign_rs256_token(
    private_key: rsa.RSAPrivateKey,
    *,
    kid: str,
    claims: dict[str, Any],
) -> str:
    return jwt.encode(
        claims,
        private_key,
        algorithm="RS256",
        headers={"kid": kid},
    )


def _base_claims(**overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    payload: dict[str, Any] = {
        "sub": "user_2abc123",
        "iss": TEST_ISSUER,
        "azp": TEST_ORIGIN,
        "exp": now + 300,
        "nbf": now - 5,
        "iat": now,
        "email": "ada.lovelace@example.com",
        "email_verified": True,
        "first_name": "Ada",
        "last_name": "Lovelace",
        "image_url": "https://img.clerk.com/ada.png",
    }
    payload.update(overrides)
    return payload


@pytest.fixture
def auth_env(
    tmp_path: Path,
) -> Iterator[dict[str, Any]]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    private_key_v1, jwk_v1 = _generate_rsa_keypair("key-v1")
    private_key_v2, jwk_v2 = _generate_rsa_keypair("key-v2")
    other_private_key, _ = _generate_rsa_keypair("key-v1")

    state: dict[str, Any] = {
        "keys": [jwk_v1],
        "jwks_status": 200,
        "jwks_calls": 0,
    }

    def jwks_handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) != TEST_JWKS_URL:
            return httpx.Response(404, json={"error": "not found"})
        state["jwks_calls"] += 1
        if state["jwks_status"] != 200:
            return httpx.Response(state["jwks_status"], json={"error": "unavailable"})
        return httpx.Response(200, json={"keys": state["keys"]})

    jwks_client = ClerkJWKSClient(transport=httpx.MockTransport(jwks_handler))
    settings = Settings(
        postgres_db="ledgerlens_test",
        postgres_user="ledgerlens_test",
        postgres_password="test-only",
        upload_dir=tmp_path / "uploads",
        clerk_issuer=TEST_ISSUER,
        clerk_jwks_url=TEST_JWKS_URL,
        clerk_authorized_parties=[TEST_ORIGIN],
    )

    def override_get_db() -> Iterator[Session]:
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_jwks_client] = lambda: jwks_client
    try:
        yield {
            "factory": factory,
            "settings": settings,
            "jwks_client": jwks_client,
            "state": state,
            "private_key_v1": private_key_v1,
            "private_key_v2": private_key_v2,
            "jwk_v1": jwk_v1,
            "jwk_v2": jwk_v2,
            "other_private_key": other_private_key,
        }
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


@pytest.mark.anyio
async def test_missing_and_malformed_tokens_return_401(
    auth_env: dict[str, Any],
) -> None:
    assert auth_env is not None
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        missing = await client.get("/api/v1/auth/me")
        assert missing.status_code == 401

        wrong_scheme = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Basic dXNlcjpwYXNz"},
        )
        assert wrong_scheme.status_code == 401

        malformed = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer not-a-jwt"},
        )
        assert malformed.status_code == 401


@pytest.mark.anyio
async def test_expired_invalid_signature_wrong_issuer_and_azp_return_401(
    auth_env: dict[str, Any],
) -> None:
    private_key_v1 = auth_env["private_key_v1"]
    other_private_key = auth_env["other_private_key"]

    expired = _sign_rs256_token(
        private_key_v1,
        kid="key-v1",
        claims=_base_claims(exp=int(time.time()) - 120),
    )
    wrong_signature = _sign_rs256_token(
        other_private_key,
        kid="key-v1",
        claims=_base_claims(),
    )
    wrong_issuer = _sign_rs256_token(
        private_key_v1,
        kid="key-v1",
        claims=_base_claims(iss="https://other-issuer.example"),
    )
    wrong_azp = _sign_rs256_token(
        private_key_v1,
        kid="key-v1",
        claims=_base_claims(azp="https://evil.example"),
    )
    unverified_email = _sign_rs256_token(
        private_key_v1,
        kid="key-v1",
        claims=_base_claims(email_verified=False),
    )
    unsigned = (
        base64.urlsafe_b64encode(json.dumps({"alg": "none", "typ": "JWT"}).encode())
        .rstrip(b"=")
        .decode()
        + "."
        + base64.urlsafe_b64encode(json.dumps(_base_claims()).encode())
        .rstrip(b"=")
        .decode()
        + "."
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        for bad_token in (
            expired,
            wrong_signature,
            wrong_issuer,
            wrong_azp,
            unverified_email,
            unsigned,
        ):
            response = await client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {bad_token}"},
            )
            assert response.status_code == 401
            assert "www-authenticate" in response.headers


@pytest.mark.anyio
async def test_valid_token_authenticates_and_syncs_user_idempotently(
    auth_env: dict[str, Any],
) -> None:
    factory: sessionmaker[Session] = auth_env["factory"]
    private_key_v1 = auth_env["private_key_v1"]

    token_1 = _sign_rs256_token(
        private_key_v1,
        kid="key-v1",
        claims=_base_claims(),
    )
    token_2 = _sign_rs256_token(
        private_key_v1,
        kid="key-v1",
        claims=_base_claims(first_name="Augusta", email="ADA.LOVELACE@EXAMPLE.COM"),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        first = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token_1}"},
        )
        assert first.status_code == 200
        first_body = first.json()
        assert first_body["clerk_user_id"] == "user_2abc123"
        assert first_body["email"] == "ada.lovelace@example.com"
        assert first_body["first_name"] == "Ada"
        assert first_body["is_active"] is True

        second = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token_2}"},
        )
        assert second.status_code == 200
        second_body = second.json()
        assert second_body["id"] == first_body["id"]
        assert second_body["first_name"] == "Augusta"
        assert second_body["email"] == "ada.lovelace@example.com"

    with factory() as db:
        count = db.scalar(select(func.count()).select_from(User))
        assert count == 1

    # Cache should have prevented a second JWKS HTTP call for key-v1.
    assert auth_env["state"]["jwks_calls"] == 1


@pytest.mark.anyio
async def test_inactive_user_returns_403_and_key_rotation_refreshes_jwks(
    auth_env: dict[str, Any],
) -> None:
    factory: sessionmaker[Session] = auth_env["factory"]
    private_key_v1 = auth_env["private_key_v1"]
    private_key_v2 = auth_env["private_key_v2"]

    token_v1 = _sign_rs256_token(
        private_key_v1,
        kid="key-v1",
        claims=_base_claims(),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        ok_resp = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token_v1}"},
        )
        assert ok_resp.status_code == 200

        # Simulate JWKS rotation before cache expiry.
        auth_env["state"]["keys"] = [auth_env["jwk_v2"]]
        token_v2 = _sign_rs256_token(
            private_key_v2,
            kid="key-v2",
            claims=_base_claims(),
        )
        rotated_resp = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token_v2}"},
        )
        assert rotated_resp.status_code == 200
        assert auth_env["state"]["jwks_calls"] == 2

        with factory() as db:
            user = db.scalar(select(User).where(User.clerk_user_id == "user_2abc123"))
            assert user is not None
            user.is_active = False
            db.commit()

        forbidden = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token_v2}"},
        )
        assert forbidden.status_code == 403


@pytest.mark.anyio
async def test_jwks_failure_fails_closed_with_401(
    auth_env: dict[str, Any],
) -> None:
    private_key_v1 = auth_env["private_key_v1"]
    auth_env["state"]["jwks_status"] = 503
    token = _sign_rs256_token(
        private_key_v1,
        kid="key-v1",
        claims=_base_claims(),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
    assert response.status_code == 401


@pytest.mark.anyio
async def test_protected_endpoints_reject_unauthenticated_while_health_stays_public(
    auth_env: dict[str, Any],
) -> None:
    assert auth_env is not None
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        for public_path in ("/health", "/api/v1/health"):
            health = await client.get(public_path)
            assert health.status_code == 200

        for protected_path in (
            "/api/v1/auth/me",
            "/api/v1/documents",
            "/api/v1/invoices",
            "/api/v1/transactions",
            "/api/v1/vendors",
            "/api/v1/reconciliation/runs",
            "/api/v1/anomalies",
            "/api/v1/investigations",
            "/api/v1/settings",
        ):
            unauthenticated = await client.get(protected_path)
            assert unauthenticated.status_code == 401, protected_path


def test_production_startup_validation_requires_clerk_settings() -> None:
    incomplete_prod = Settings(
        app_env="production",
        postgres_db="ledgerlens_test",
        postgres_user="ledgerlens_test",
        postgres_password="test-only",
    )
    with pytest.raises(ValueError, match="Clerk authentication"):
        validate_startup_configuration(incomplete_prod)

    complete_prod = Settings(
        app_env="production",
        postgres_db="ledgerlens_test",
        postgres_user="ledgerlens_test",
        postgres_password="test-only",
        clerk_issuer=TEST_ISSUER,
        clerk_jwks_url=TEST_JWKS_URL,
        clerk_authorized_parties=[TEST_ORIGIN],
    )
    assert validate_startup_configuration(complete_prod) == []

import asyncio
import logging
import time
from typing import Annotated, Any
from weakref import WeakKeyDictionary

import httpx
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError, PyJWK
from jwt.exceptions import PyJWKError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import ClerkTokenClaims
from app.services.users import UserSyncPersistenceError, sync_clerk_user

logger = logging.getLogger(__name__)

ALLOWED_CLERK_ALGORITHMS = ("RS256",)
CLOCK_SKEW_LEEWAY_SECONDS = 10
CLERK_BACKEND_API_USERS_URL = "https://api.clerk.com/v1/users"

bearer_scheme = HTTPBearer(auto_error=False)


class ClerkAuthError(Exception):
    pass


def _is_valid_email(value: str | None) -> bool:
    if not value or "@" not in value:
        return False
    local, _, domain = value.strip().partition("@")
    return bool(local and domain and "." in domain and " " not in value.strip())


def _optional_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


class ClerkJWKSClient:
    """Thread/loop-safe cached JWKS resolver with rotation-aware refresh."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._keys_by_kid: dict[str, dict[str, Any]] = {}
        self._expires_at: float = 0.0
        self._transport = transport
        self._locks: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
            WeakKeyDictionary()
        )

    def clear_cache(self) -> None:
        self._keys_by_kid = {}
        self._expires_at = 0.0

    def _get_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        lock = self._locks.get(loop)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[loop] = lock
        return lock

    async def _fetch_jwks(
        self,
        *,
        jwks_url: str,
        timeout_seconds: float,
    ) -> dict[str, dict[str, Any]]:
        try:
            async with httpx.AsyncClient(
                timeout=timeout_seconds,
                transport=self._transport,
            ) as client:
                response = await client.get(
                    jwks_url,
                    headers={"Accept": "application/json"},
                )
        except httpx.HTTPError as exc:
            logger.warning("Failed to fetch Clerk JWKS: %s", type(exc).__name__)
            raise ClerkAuthError("Unable to retrieve signing keys") from exc

        if response.status_code != 200:
            logger.warning(
                "Clerk JWKS endpoint returned HTTP %s", response.status_code
            )
            raise ClerkAuthError("Unable to retrieve signing keys")

        try:
            payload = response.json()
        except ValueError as exc:
            logger.warning("Invalid JSON payload from Clerk JWKS endpoint")
            raise ClerkAuthError("Malformed signing key response") from exc

        raw_keys = payload.get("keys") if isinstance(payload, dict) else None
        if not isinstance(raw_keys, list) or not raw_keys:
            raise ClerkAuthError("No signing keys available")

        parsed: dict[str, dict[str, Any]] = {}
        for item in raw_keys:
            if isinstance(item, dict) and isinstance(item.get("kid"), str) and item["kid"]:
                parsed[item["kid"]] = item
        if not parsed:
            raise ClerkAuthError("No usable signing keys found")
        return parsed

    async def get_signing_key(
        self,
        kid: str,
        *,
        jwks_url: str,
        cache_ttl_seconds: int,
        timeout_seconds: float,
    ) -> Any:
        now = time.monotonic()
        cached_jwk = self._keys_by_kid.get(kid) if now < self._expires_at else None
        if cached_jwk is None:
            async with self._get_lock():
                now = time.monotonic()
                cached_jwk = (
                    self._keys_by_kid.get(kid) if now < self._expires_at else None
                )
                if cached_jwk is None:
                    self._keys_by_kid = await self._fetch_jwks(
                        jwks_url=jwks_url,
                        timeout_seconds=timeout_seconds,
                    )
                    self._expires_at = time.monotonic() + cache_ttl_seconds
                    cached_jwk = self._keys_by_kid.get(kid)

        if cached_jwk is None:
            raise ClerkAuthError("Unknown JWT signing key")

        try:
            return PyJWK.from_dict(cached_jwk).key
        except PyJWKError as exc:
            raise ClerkAuthError("Invalid signing key material") from exc


_default_jwks_client = ClerkJWKSClient()


def get_jwks_client() -> ClerkJWKSClient:
    return _default_jwks_client


async def _fetch_clerk_user_profile(
    clerk_user_id: str,
    *,
    secret_key: str,
    timeout_seconds: float,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(
            timeout=timeout_seconds,
            transport=transport,
        ) as client:
            response = await client.get(
                f"{CLERK_BACKEND_API_USERS_URL}/{clerk_user_id}",
                headers={
                    "Authorization": f"Bearer {secret_key}",
                    "Accept": "application/json",
                },
            )
    except httpx.HTTPError as exc:
        logger.warning(
            "Failed to query Clerk user profile: %s", type(exc).__name__
        )
        raise ClerkAuthError("Unable to resolve user profile") from exc

    if response.status_code != 200:
        logger.warning(
            "Clerk user profile lookup failed with HTTP %s",
            response.status_code,
        )
        raise ClerkAuthError("Unable to resolve user profile")

    try:
        data = response.json()
    except ValueError as exc:
        raise ClerkAuthError("Malformed Clerk user profile response") from exc
    if not isinstance(data, dict):
        raise ClerkAuthError("Malformed Clerk user profile response")
    return data


def _extract_verified_email_from_profile(profile: dict[str, Any]) -> str | None:
    addresses = profile.get("email_addresses")
    if not isinstance(addresses, list):
        return None
    primary_id = profile.get("primary_email_address_id")
    ordered_addresses = sorted(
        (item for item in addresses if isinstance(item, dict)),
        key=lambda item: 0 if item.get("id") == primary_id else 1,
    )
    for entry in ordered_addresses:
        email = _optional_str(entry.get("email_address"))
        verification = entry.get("verification")
        if isinstance(verification, dict):
            status_value = verification.get("status")
            if status_value != "verified":
                continue
        if _is_valid_email(email):
            return email
    return None


async def verify_clerk_token(
    token: str,
    *,
    settings: Settings,
    jwks_client: ClerkJWKSClient,
    backend_api_transport: httpx.AsyncBaseTransport | None = None,
) -> ClerkTokenClaims:
    if not token or not token.strip():
        raise ClerkAuthError("Missing bearer token")

    if not settings.clerk_configured or not settings.clerk_jwks_url or not settings.clerk_issuer:
        raise ClerkAuthError("Clerk authentication is not configured")

    try:
        header = jwt.get_unverified_header(token)
    except InvalidTokenError as exc:
        raise ClerkAuthError("Malformed token header") from exc

    algorithm = header.get("alg")
    kid = header.get("kid")
    if algorithm not in ALLOWED_CLERK_ALGORITHMS:
        raise ClerkAuthError("Unsupported JWT signing algorithm")
    if not isinstance(kid, str) or not kid.strip():
        raise ClerkAuthError("Missing JWT key identifier")

    signing_key = await jwks_client.get_signing_key(
        kid,
        jwks_url=settings.clerk_jwks_url,
        cache_ttl_seconds=settings.clerk_jwks_cache_ttl_seconds,
        timeout_seconds=settings.clerk_jwks_timeout_seconds,
    )

    try:
        payload = jwt.decode(
            token,
            key=signing_key,
            algorithms=list(ALLOWED_CLERK_ALGORITHMS),
            issuer=settings.clerk_issuer,
            leeway=CLOCK_SKEW_LEEWAY_SECONDS,
            options={
                "require": ["exp", "sub", "iss"],
                "verify_aud": False,
                "verify_exp": True,
                "verify_nbf": True,
                "verify_iss": True,
                "verify_signature": True,
            },
        )
    except InvalidTokenError as exc:
        raise ClerkAuthError("Invalid or expired JWT") from exc

    azp = _optional_str(payload.get("azp"))
    normalized_azp = azp.rstrip("/") if azp else None
    if settings.clerk_authorized_parties:
        if (
            not normalized_azp
            or normalized_azp not in settings.clerk_authorized_parties
        ):
            raise ClerkAuthError("Unauthorized token azp claim")

    sub = _optional_str(payload.get("sub"))
    if not sub:
        raise ClerkAuthError("Missing token subject")

    email_verified = payload.get("email_verified")
    if email_verified is False:
        raise ClerkAuthError("Email address is not verified")

    email = (
        _optional_str(payload.get("email"))
        or _optional_str(payload.get("email_address"))
        or _optional_str(payload.get("primary_email_address"))
    )
    first_name = _optional_str(payload.get("first_name")) or _optional_str(
        payload.get("given_name")
    )
    last_name = _optional_str(payload.get("last_name")) or _optional_str(
        payload.get("family_name")
    )
    image_url = _optional_str(payload.get("image_url")) or _optional_str(
        payload.get("picture")
    )

    if email is None and settings.clerk_secret_key is not None:
        profile = await _fetch_clerk_user_profile(
            sub,
            secret_key=settings.clerk_secret_key.get_secret_value(),
            timeout_seconds=settings.clerk_jwks_timeout_seconds,
            transport=backend_api_transport,
        )
        email = _extract_verified_email_from_profile(profile)
        first_name = first_name or _optional_str(profile.get("first_name"))
        last_name = last_name or _optional_str(profile.get("last_name"))
        image_url = image_url or _optional_str(profile.get("image_url"))

    if not _is_valid_email(email):
        raise ClerkAuthError("Verified email claim missing from token")

    return ClerkTokenClaims(
        sub=sub,
        iss=str(payload["iss"]),
        azp=normalized_azp,
        exp=int(payload["exp"]),
        email=email.strip().lower() if email else None,
        email_verified=email_verified if isinstance(email_verified, bool) else None,
        first_name=first_name,
        last_name=last_name,
        image_url=image_url,
    )


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    jwks_client: Annotated[ClerkJWKSClient, Depends(get_jwks_client)],
) -> User:
    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or not credentials.credentials.strip()
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        claims = await verify_clerk_token(
            credentials.credentials,
            settings=settings,
            jwks_client=jwks_client,
        )
    except ClerkAuthError as exc:
        logger.info("Authentication rejected: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    assert claims.email is not None
    try:
        user = sync_clerk_user(
            db,
            clerk_user_id=claims.sub,
            email=claims.email,
            first_name=claims.first_name,
            last_name=claims.last_name,
            image_url=claims.image_url,
        )
    except UserSyncPersistenceError as exc:
        logger.error("User synchronization failed for verified subject")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service unavailable",
        ) from exc

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive",
        )

    return user

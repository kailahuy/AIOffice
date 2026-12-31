from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings


@dataclass(frozen=True)
class Principal:
    subject: str
    tenant_id: str
    role: str = "member"
    key_id: str = "local"

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    def require(self, *roles: str) -> None:
        if self.role not in roles:
            raise HTTPException(
                status_code=403,
                detail=f"Role '{self.role}' cannot perform this action.",
            )


bearer = HTTPBearer(auto_error=False)


def _api_keys() -> list[dict]:
    raw = str(settings.auth_api_keys or "").strip()
    if not raw:
        return []
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("AUTH_API_KEYS must be a valid JSON array.") from exc
    if not isinstance(payload, list):
        raise RuntimeError("AUTH_API_KEYS must be a JSON array.")
    return [item for item in payload if isinstance(item, dict)]


@lru_cache(maxsize=4)
def _jwks_client(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(
        url,
        cache_keys=True,
        lifespan=300,
        timeout=10,
    )


def _oidc_principal(token: str) -> Principal:
    if not settings.auth_oidc_jwks_url:
        raise RuntimeError("AUTH_OIDC_JWKS_URL is required when AUTH_MODE=oidc.")
    if not settings.auth_oidc_issuer:
        raise RuntimeError("AUTH_OIDC_ISSUER is required when AUTH_MODE=oidc.")
    if not settings.auth_oidc_audience:
        raise RuntimeError("AUTH_OIDC_AUDIENCE is required when AUTH_MODE=oidc.")
    try:
        signing_key = _jwks_client(
            settings.auth_oidc_jwks_url
        ).get_signing_key_from_jwt(token)
        algorithms = [
            item.strip()
            for item in settings.auth_oidc_algorithms.split(",")
            if item.strip()
        ]
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=algorithms,
            audience=settings.auth_oidc_audience,
            issuer=settings.auth_oidc_issuer,
            options={
                "require": ["exp", "iat", "sub"],
            },
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=401,
            detail=f"Invalid OIDC token: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except (OSError, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail=f"OIDC identity provider unavailable: {exc}",
        ) from exc

    subject = str(claims.get("sub") or "").strip()
    tenant_id = str(claims.get(settings.auth_oidc_tenant_claim) or "").strip()
    role_claim = claims.get(settings.auth_oidc_role_claim)
    if isinstance(role_claim, list):
        role = next(
            (
                item for item in ("admin", "member", "viewer")
                if item in role_claim
            ),
            "viewer",
        )
    else:
        role = str(role_claim or "viewer")
    if role not in {"admin", "member", "viewer"}:
        role = "viewer"
    if not subject or not tenant_id:
        raise HTTPException(
            status_code=403,
            detail=(
                "OIDC token is missing required subject or tenant claim "
                f"'{settings.auth_oidc_tenant_claim}'."
            ),
        )
    return Principal(
        subject=subject,
        tenant_id=tenant_id,
        role=role,
        key_id=str(signing_key.key_id or "oidc"),
    )


def authenticate(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Principal:
    mode = str(settings.auth_mode or "disabled").lower()
    if mode == "disabled":
        return Principal(
            subject="local-user",
            tenant_id="local",
            role="admin",
        )
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="A valid Bearer API key is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if mode == "oidc":
        principal = _oidc_principal(credentials.credentials)
        request.state.principal = principal
        return principal
    if mode not in {"required", "api_key"}:
        raise RuntimeError(
            "AUTH_MODE must be disabled, required, api_key or oidc."
        )
    presented = credentials.credentials.encode("utf-8")
    digest = hashlib.sha256(presented).hexdigest()
    selected = None
    for key in _api_keys():
        configured = str(key.get("key") or "").encode("utf-8")
        if configured and hmac.compare_digest(
            hashlib.sha256(configured).hexdigest(),
            digest,
        ):
            selected = key
            break
    if selected is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid API key.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    role = str(selected.get("role") or "member")
    if role not in {"admin", "member", "viewer"}:
        role = "viewer"
    principal = Principal(
        subject=str(selected.get("subject") or "api-user"),
        tenant_id=str(selected.get("tenant_id") or "default"),
        role=role,
        key_id=str(selected.get("id") or digest[:12]),
    )
    request.state.principal = principal
    return principal

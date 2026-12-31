#!/usr/bin/env python3
"""Disposable local OIDC-compatible issuer for AVCO integration testing."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


HOST = "127.0.0.1"
PORT = 8081
ISSUER = f"http://{HOST}:{PORT}"
AUDIENCE = "avco-local"
KEY_ID = "avco-local-key-1"
STATE_DIR = Path(__file__).resolve().parent.parent / ".local-oidc"
PRIVATE_KEY_PATH = STATE_DIR / "private.pem"
PUBLIC_KEY_PATH = STATE_DIR / "public.pem"


def load_or_create_key():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if PRIVATE_KEY_PATH.exists():
        return serialization.load_pem_private_key(
            PRIVATE_KEY_PATH.read_bytes(),
            password=None,
        )
    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )
    PRIVATE_KEY_PATH.write_bytes(private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ))
    PUBLIC_KEY_PATH.write_bytes(private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ))
    return private_key


PRIVATE_KEY = load_or_create_key()


def jwk():
    numbers = PRIVATE_KEY.public_key().public_numbers()
    return {
        "kty": "RSA",
        "use": "sig",
        "kid": KEY_ID,
        "alg": "RS256",
        "n": jwt.utils.base64url_encode(
            numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")
        ).decode(),
        "e": jwt.utils.base64url_encode(
            numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")
        ).decode(),
    }


def token(subject: str, tenant: str, role: str):
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": subject,
            "tenant_id": tenant,
            "role": role,
            "iat": now,
            "nbf": now - timedelta(seconds=5),
            "exp": now + timedelta(hours=8),
            "iss": ISSUER,
            "aud": AUDIENCE,
        },
        PRIVATE_KEY,
        algorithm="RS256",
        headers={"kid": KEY_ID},
    )


class Handler(BaseHTTPRequestHandler):
    def _json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/.well-known/openid-configuration":
            self._json({
                "issuer": ISSUER,
                "jwks_uri": f"{ISSUER}/.well-known/jwks.json",
                "token_endpoint": f"{ISSUER}/token",
                "response_types_supported": ["token"],
                "subject_types_supported": ["public"],
                "id_token_signing_alg_values_supported": ["RS256"],
            })
            return
        if path == "/.well-known/jwks.json":
            self._json({"keys": [jwk()]})
            return
        users = {
            "/token/admin": ("local-admin", "local-company", "admin"),
            "/token/member": ("local-member", "local-company", "member"),
            "/token/viewer": ("local-viewer", "local-company", "viewer"),
        }
        if path in users:
            subject, tenant, role = users[path]
            self._json({
                "access_token": token(subject, tenant, role),
                "token_type": "Bearer",
                "expires_in": 8 * 60 * 60,
                "issuer": ISSUER,
                "audience": AUDIENCE,
                "subject": subject,
                "tenant_id": tenant,
                "role": role,
            })
            return
        self._json({
            "error": "not_found",
            "available_endpoints": [
                "/.well-known/openid-configuration",
                "/.well-known/jwks.json",
                "/token/admin",
                "/token/member",
                "/token/viewer",
            ],
        }, 404)

    def log_message(self, fmt, *_args):
        return


if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(
        json.dumps({
            "issuer": ISSUER,
            "audience": AUDIENCE,
            "jwks_url": f"{ISSUER}/.well-known/jwks.json",
            "tokens": [
                f"{ISSUER}/token/admin",
                f"{ISSUER}/token/member",
                f"{ISSUER}/token/viewer",
            ],
        }),
        flush=True,
    )
    server.serve_forever()

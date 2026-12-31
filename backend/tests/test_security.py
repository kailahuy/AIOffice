import json
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.core.security import authenticate
from app.main import project_for_principal
from app.models import Project
from app.core.security import Principal


class _Request:
    state = type("State", (), {})()


class SecurityTests(unittest.TestCase):
    def test_disabled_auth_preserves_local_admin_mode(self):
        with patch("app.core.security.settings.auth_mode", "disabled"):
            principal = authenticate(_Request(), None)
        self.assertEqual(principal.tenant_id, "local")
        self.assertEqual(principal.role, "admin")

    def test_required_auth_accepts_configured_tenant_key(self):
        keys = json.dumps([{
            "id": "finance-api",
            "key": "secret-long-key",
            "subject": "finance-user",
            "tenant_id": "finance",
            "role": "member",
        }])
        with (
            patch("app.core.security.settings.auth_mode", "required"),
            patch("app.core.security.settings.auth_api_keys", keys),
        ):
            principal = authenticate(
                _Request(),
                HTTPAuthorizationCredentials(
                    scheme="Bearer",
                    credentials="secret-long-key",
                ),
            )
        self.assertEqual(principal.subject, "finance-user")
        self.assertEqual(principal.tenant_id, "finance")
        self.assertEqual(principal.role, "member")

    def test_required_auth_rejects_missing_or_invalid_key(self):
        with patch("app.core.security.settings.auth_mode", "required"):
            with self.assertRaises(HTTPException) as missing:
                authenticate(_Request(), None)
            self.assertEqual(missing.exception.status_code, 401)
            with self.assertRaises(HTTPException) as invalid:
                authenticate(
                    _Request(),
                    HTTPAuthorizationCredentials(
                        scheme="Bearer",
                        credentials="wrong",
                    ),
                )
            self.assertEqual(invalid.exception.status_code, 401)

    def test_oidc_auth_verifies_issuer_audience_and_claims(self):
        private_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048,
        )
        now = datetime.now(timezone.utc)
        token = jwt.encode(
            {
                "sub": "oidc-user-1",
                "tenant_id": "tenant-finance",
                "role": ["viewer", "member"],
                "iat": now,
                "exp": now + timedelta(minutes=5),
                "iss": "https://identity.example/",
                "aud": "avco-api",
            },
            private_key,
            algorithm="RS256",
            headers={"kid": "test-key"},
        )
        signing_key = SimpleNamespace(
            key=private_key.public_key(),
            key_id="test-key",
        )
        client = SimpleNamespace(
            get_signing_key_from_jwt=lambda _token: signing_key,
        )
        with (
            patch("app.core.security.settings.auth_mode", "oidc"),
            patch(
                "app.core.security.settings.auth_oidc_jwks_url",
                "https://identity.example/jwks",
            ),
            patch(
                "app.core.security.settings.auth_oidc_issuer",
                "https://identity.example/",
            ),
            patch(
                "app.core.security.settings.auth_oidc_audience",
                "avco-api",
            ),
            patch("app.core.security._jwks_client", return_value=client),
        ):
            principal = authenticate(
                _Request(),
                HTTPAuthorizationCredentials(
                    scheme="Bearer",
                    credentials=token,
                ),
            )

        self.assertEqual(principal.subject, "oidc-user-1")
        self.assertEqual(principal.tenant_id, "tenant-finance")
        self.assertEqual(principal.role, "member")
        self.assertEqual(principal.key_id, "test-key")

    def test_oidc_auth_rejects_wrong_audience(self):
        private_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048,
        )
        now = datetime.now(timezone.utc)
        token = jwt.encode(
            {
                "sub": "oidc-user-1",
                "tenant_id": "tenant-finance",
                "iat": now,
                "exp": now + timedelta(minutes=5),
                "iss": "https://identity.example/",
                "aud": "other-api",
            },
            private_key,
            algorithm="RS256",
            headers={"kid": "test-key"},
        )
        client = SimpleNamespace(
            get_signing_key_from_jwt=lambda _token: SimpleNamespace(
                key=private_key.public_key(),
                key_id="test-key",
            ),
        )
        with (
            patch("app.core.security.settings.auth_mode", "oidc"),
            patch("app.core.security.settings.auth_oidc_jwks_url", "https://identity.example/jwks"),
            patch("app.core.security.settings.auth_oidc_issuer", "https://identity.example/"),
            patch("app.core.security.settings.auth_oidc_audience", "avco-api"),
            patch("app.core.security._jwks_client", return_value=client),
        ):
            with self.assertRaises(HTTPException) as rejected:
                authenticate(
                    _Request(),
                    HTTPAuthorizationCredentials(
                        scheme="Bearer",
                        credentials=token,
                    ),
                )
        self.assertEqual(rejected.exception.status_code, 401)

    def test_viewer_role_cannot_submit_work(self):
        with self.assertRaises(HTTPException) as denied:
            Principal(
                subject="reviewer",
                tenant_id="finance",
                role="viewer",
            ).require("admin", "member")
        self.assertEqual(denied.exception.status_code, 403)

    def test_project_lookup_is_tenant_and_owner_scoped(self):
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=engine)
        session = sessionmaker(bind=engine)()
        own = Project(
            title="Own",
            request="Own task",
            tenant_id="finance",
            owner_id="alice",
            status="COMPLETED",
        )
        other = Project(
            title="Other",
            request="Other task",
            tenant_id="marketing",
            owner_id="bob",
            status="COMPLETED",
        )
        session.add_all([own, other])
        session.commit()

        self.assertEqual(
            project_for_principal(
                own.id,
                session,
                Principal("alice", "finance", "member"),
            ).id,
            own.id,
        )
        with self.assertRaises(HTTPException) as hidden:
            project_for_principal(
                other.id,
                session,
                Principal("alice", "finance", "member"),
            )
        self.assertEqual(hidden.exception.status_code, 404)
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


if __name__ == "__main__":
    unittest.main()

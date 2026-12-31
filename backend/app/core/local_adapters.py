from __future__ import annotations

from pathlib import Path
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings


def _fernet() -> Fernet:
    configured = str(settings.local_secret_master_key or "").strip()
    if configured:
        try:
            return Fernet(configured.encode("utf-8"))
        except ValueError as exc:
            raise ValueError(
                "LOCAL_SECRET_MASTER_KEY must be a valid Fernet key."
            ) from exc

    key_file = Path(settings.uploads_dir).expanduser().resolve().parent / ".avco-local-secret.key"
    key_file.parent.mkdir(parents=True, exist_ok=True)
    if key_file.exists():
        raw = key_file.read_bytes().strip()
    else:
        raw = Fernet.generate_key()
        key_file.write_bytes(raw)
        key_file.chmod(0o600)
    return Fernet(raw)


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("The local secret cannot be decrypted with the current master key.") from exc


def key_fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def generate_local_master_key() -> str:
    return Fernet.generate_key().decode("ascii")

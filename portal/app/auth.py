"""HMAC-SHA256 cookie auth, PBKDF2 PIN hashing, and Bearer token checks for Client 3D Portal."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any


def get_secret_key() -> str:
    return os.environ.get("PORTAL_SECRET_KEY", "dev-change-me-in-production-secret-key")


def get_admin_password() -> str:
    return os.environ.get("PORTAL_ADMIN_PASSWORD", "admin1234")


def get_publish_token() -> str:
    return os.environ.get("PORTAL_PUBLISH_TOKEN", "dev-publish-token-change-me")


def verify_publish_token(auth_header: str | None) -> bool:
    expected = get_publish_token().strip()
    if not expected or not auth_header:
        return False
    parts = auth_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return False
    return hmac.compare_digest(parts[1].strip(), expected)


def hash_pin(pin: str) -> str:
    clean = pin.strip()
    if not clean:
        return ""
    salt = secrets.token_hex(8)
    dk = hashlib.pbkdf2_hmac("sha256", clean.encode("utf-8"), salt.encode("utf-8"), 60_000).hex()
    return f"{salt}${dk}"


def verify_pin(pin: str, stored_hash: str) -> bool:
    if not stored_hash:
        return True
    if "$" not in stored_hash:
        return False
    salt, dk_expected = stored_hash.split("$", 1)
    dk = hashlib.pbkdf2_hmac("sha256", pin.strip().encode("utf-8"), salt.encode("utf-8"), 60_000).hex()
    return hmac.compare_digest(dk, dk_expected)


def sign_session(payload: dict[str, Any], ttl_sec: int = 86400 * 7) -> str:
    body = {**payload, "exp": int(time.time()) + ttl_sec}
    raw = base64.urlsafe_b64encode(json.dumps(body, separators=(",", ":")).encode("utf-8")).decode("ascii")
    sig = hmac.new(get_secret_key().encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def verify_session(token: str | None) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    raw, sig = token.rsplit(".", 1)
    expected = hmac.new(get_secret_key().encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8"))
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        return data
    except Exception:
        return None

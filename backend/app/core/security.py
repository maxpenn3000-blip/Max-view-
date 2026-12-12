"""Password hashing (scrypt, stdlib) and signed session tokens (HMAC-SHA256, stdlib)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import sys
import time

_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, salt_hex, dk_hex = encoded.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    dk = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), **_SCRYPT)
    return hmac.compare_digest(dk.hex(), dk_hex)


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def issue_session(secret: str, ttl_seconds: int, *, now: float | None = None) -> str:
    now = time.time() if now is None else now
    payload = _b64(json.dumps({"sub": "owner", "exp": int(now + ttl_seconds),
                               "jti": secrets.token_hex(8)}).encode())
    sig = _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def verify_session(token: str, secret: str, *, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    try:
        payload, sig = token.split(".")
    except ValueError:
        return False
    expected = _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        return False
    try:
        data = json.loads(_unb64(payload))
    except (ValueError, json.JSONDecodeError):
        return False
    return data.get("sub") == "owner" and isinstance(data.get("exp"), int) and data["exp"] > now


if __name__ == "__main__":  # python -m app.core.security hash  (reads password from stdin)
    if sys.argv[1:] == ["hash"]:
        pw = sys.stdin.readline().rstrip("\n")
        if len(pw) < 10:
            sys.exit("Password must be at least 10 characters.")
        print(hash_password(pw))
    else:
        sys.exit("usage: python -m app.core.security hash < password")

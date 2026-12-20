"""Encryption helpers.

Two kinds of secrets:
- STATE_KEY: a random 32-byte key (base64) only the GitHub workflow knows. It
  protects the Garmin login tokens and the raw history stored in the repo.
- DASHBOARD_PASSWORD: what you type on your phone. The dashboard data is
  encrypted with a key derived from it (PBKDF2-SHA256 + AES-256-GCM), and the
  browser decrypts it locally with WebCrypto.
"""
from __future__ import annotations

import base64
import json
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

PBKDF2_ITERATIONS = 310_000


def new_state_key() -> str:
    return base64.b64encode(os.urandom(32)).decode()


def _state_aes(state_key: str) -> AESGCM:
    key = base64.b64decode(state_key)
    if len(key) != 32:
        raise ValueError("STATE_KEY must be 32 bytes, base64-encoded")
    return AESGCM(key)


def encrypt_state(plaintext: bytes, state_key: str) -> bytes:
    nonce = os.urandom(12)
    return base64.b64encode(nonce + _state_aes(state_key).encrypt(nonce, plaintext, None))


def decrypt_state(blob: bytes, state_key: str) -> bytes:
    raw = base64.b64decode(blob)
    return _state_aes(state_key).decrypt(raw[:12], raw[12:], None)


def _derive(password: str, salt: bytes, iterations: int) -> bytes:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=iterations)
    return kdf.derive(password.encode("utf-8"))


def encrypt_for_browser(plaintext: bytes, password: str) -> str:
    salt, iv = os.urandom(16), os.urandom(12)
    ct = AESGCM(_derive(password, salt, PBKDF2_ITERATIONS)).encrypt(iv, plaintext, None)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return json.dumps({"v": 1, "iter": PBKDF2_ITERATIONS, "salt": b64(salt), "iv": b64(iv), "ct": b64(ct)})


def decrypt_from_browser_format(blob: str, password: str) -> bytes:
    d = json.loads(blob)
    key = _derive(password, base64.b64decode(d["salt"]), d["iter"])
    return AESGCM(key).decrypt(base64.b64decode(d["iv"]), base64.b64decode(d["ct"]), None)

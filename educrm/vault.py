"""The vault: the only place that can turn stored bytes back into a phone number.

Contact details and message text are encrypted with AES-256-GCM. Each value is
tied to its own row, so a stored value copied onto another student will not open.
To find a student by number we store a keyed fingerprint (HMAC), never the number.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


class VaultError(Exception):
    """A stored value could not be opened with this key."""


def _derive(master: bytes, purpose: str) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=f"educrm/{purpose}/v1".encode()).derive(master)


class Vault:
    def __init__(self, master: bytes):
        if len(master) != 32:
            raise ValueError("The master key must be 32 bytes")
        self._cipher = AESGCM(_derive(master, "seal"))
        self._index_key = _derive(master, "index")
        self.log_key = _derive(master, "log")
        self.hook_key = _derive(master, "hook")
        self.backup_key = _derive(master, "backup")

    @classmethod
    def open_or_create(cls, path: Path) -> "Vault":
        """Load the master key, creating it on the very first run."""
        if path.exists():
            master = base64.b64decode(path.read_text(encoding="ascii").strip())
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            master = secrets.token_bytes(32)
            handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(handle, "w", encoding="ascii") as f:
                f.write(base64.b64encode(master).decode())
        return cls(master)

    def seal(self, text: str, context: str) -> bytes:
        nonce = secrets.token_bytes(12)
        return nonce + self._cipher.encrypt(nonce, text.encode("utf-8"), context.encode())

    def open(self, blob: bytes, context: str) -> str:
        try:
            return self._cipher.decrypt(blob[:12], blob[12:], context.encode()).decode("utf-8")
        except (InvalidTag, ValueError) as error:
            raise VaultError("This value cannot be opened") from error

    def fingerprint(self, kind: str, value: str) -> str:
        """Same input, same fingerprint, but it cannot be reversed without the key."""
        return hmac.new(self._index_key, f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()[:40]


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
        attempt = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(attempt, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False

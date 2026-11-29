"""Fernet symmetric encryption utilities for storing credentials and keys at rest."""

from __future__ import annotations

import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from .config import settings


class SecretVault:
    """Encrypts and decrypts sensitive strings and JSON dictionaries."""

    def __init__(self, key: bytes | None = None) -> None:
        self._fernet = Fernet(key or settings.secret_key)

    def encrypt_str(self, plaintext: str) -> str:
        if plaintext == "":
            return ""
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt_str(self, token: str | None) -> str:
        if not token:
            return ""
        try:
            return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Unable to decrypt stored secret; secret key may have changed.") from exc

    def encrypt_json(self, data: dict[str, Any] | None) -> str | None:
        if data is None:
            return None
        raw = json.dumps(data, separators=(",", ":"))
        return self.encrypt_str(raw)

    def decrypt_json(self, token: str | None) -> dict[str, Any]:
        if not token:
            return {}
        raw = self.decrypt_str(token)
        if not raw:
            return {}
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}


vault = SecretVault()

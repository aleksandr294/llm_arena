"""Encryption at rest of user-supplied credentials.

Fernet is authenticated (AES-128-CBC with HMAC-SHA256), so a modified token
fails to decrypt instead of producing a value. ``MultiFernet`` encrypts with
the first key and decrypts with any, which is what makes key rotation
possible without downtime.
"""

import json
from collections.abc import Sequence
from typing import Any

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from components.core.exceptions import CredentialDecryptionError


class CredentialCipher:
    def __init__(self, keys: Sequence[str]) -> None:
        if not keys:
            raise ValueError("at least one key is required")
        self._fernet = MultiFernet([Fernet(key) for key in keys])

    def encrypt(self, payload: dict[str, Any]) -> str:
        return self._fernet.encrypt(json.dumps(payload).encode()).decode()

    def decrypt(self, token: str) -> dict[str, Any]:
        try:
            data = json.loads(self._fernet.decrypt(token.encode()))
        except (InvalidToken, ValueError, UnicodeError):
            # ``from None``: the cause could quote the token.
            raise CredentialDecryptionError from None
        if not isinstance(data, dict):
            raise CredentialDecryptionError
        return data

    def rotate(self, token: str) -> str:
        """Re-encrypt ``token`` under the first key."""
        try:
            return self._fernet.rotate(token.encode()).decode()
        except (InvalidToken, ValueError, UnicodeError):
            raise CredentialDecryptionError from None

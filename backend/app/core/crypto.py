"""Symmetric token encryption utilities using Fernet (AES-128-CBC + HMAC-SHA256)."""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken


class CryptoConfigurationError(RuntimeError):
    """Raised when TOKEN_ENCRYPTION_KEY is missing or malformed for encrypted storage."""


class TokenDecryptionError(RuntimeError):
    """Raised when stored ciphertext cannot be decrypted with configured keys."""


class TokenEncryptor:
    """Encrypt and decrypt sensitive OAuth tokens before persistence."""

    def __init__(self, key: str | None) -> None:
        raw = (key or "").strip()
        if not raw:
            raise CryptoConfigurationError(
                "TOKEN_ENCRYPTION_KEY must be configured before storing OAuth tokens."
            )
        self._fernet = self._build_fernet(raw)

    @staticmethod
    def _build_fernet(raw: str) -> Fernet:
        # Accept either a standard 44-char Fernet key or derive a deterministic 32-byte key
        # from any >=32 char high-entropy secret string.
        try:
            return Fernet(raw.encode("utf-8"))
        except Exception:
            if len(raw) < 32:
                raise CryptoConfigurationError(
                    "TOKEN_ENCRYPTION_KEY must be a valid Fernet base64 key or at least 32 characters."
                )
            digest = hashlib.sha256(raw.encode("utf-8")).digest()
            derived = base64.urlsafe_b64encode(digest)
            return Fernet(derived)

    def encrypt(self, plaintext: str) -> str:
        """Encrypt a plaintext secret into a UTF-8 Fernet token."""
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        """Decrypt a stored Fernet token back into plaintext."""
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise TokenDecryptionError(
                "Stored OAuth token could not be decrypted. Check TOKEN_ENCRYPTION_KEY."
            ) from exc

    @staticmethod
    def generate_key() -> str:
        """Generate a fresh random Fernet key string."""
        return Fernet.generate_key().decode("utf-8")

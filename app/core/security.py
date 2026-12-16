"""API key generation, SHA-256 hashing, and constant-time secret comparison."""

import hashlib
import hmac
import secrets

API_KEY_PREFIX: str = "dm_live_"
API_KEY_BYTE_LENGTH: int = 24


def generate_api_key() -> str:
    """Generate a cryptographically secure API key with the dm_live_ prefix."""
    return f"{API_KEY_PREFIX}{secrets.token_hex(API_KEY_BYTE_LENGTH)}"


def hash_api_key(api_key: str) -> str:
    """Return the lowercase 64-character SHA-256 hex digest of an API key."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def verify_api_key(api_key: str, expected_hash: str) -> bool:
    """Verify a plaintext API key against a stored SHA-256 hash in constant time."""
    if not api_key or not expected_hash:
        return False
    computed_hash = hash_api_key(api_key)
    return hmac.compare_digest(computed_hash, expected_hash)


def verify_admin_secret(provided_secret: str | None, configured_secret: str) -> bool:
    """Compare a provided X-Admin-Secret header against the configured secret."""
    if not provided_secret or not configured_secret:
        return False
    return hmac.compare_digest(provided_secret, configured_secret)

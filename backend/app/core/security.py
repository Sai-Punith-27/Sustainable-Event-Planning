"""
Core cryptographic and security utilities for Phase 4.1.
Implements:
- NIST SP 800-63B compliant password validation (minimum 12 characters, blocklist screening)
- Argon2id password hashing and constant-time verification via argon2-cffi
- Short-lived JWT access token generation and strict claims verification via PyJWT
- High-entropy refresh token generation and SHA-256 one-way hashing
- Symmetric AES-256-GCM encryption for zero-plaintext concurrent grace-window payloads
"""

import base64
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Set, Tuple, Union

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from backend.app.core.config import settings

# ---------------------------------------------------------------------------
# 1. Argon2id Password Hasher (RFC 9106 Recommended Parameters)
# ---------------------------------------------------------------------------
# memory_cost=65536 (64 MiB), time_cost=3 iterations, parallelism=4 threads,
# salt_len=16 bytes, hash_len=32 bytes
pwd_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
)


def hash_password(password: str) -> str:
    """Hashes a plaintext password using Argon2id with 64 MiB memory cost and 16-byte salt."""
    return pwd_hasher.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Verifies a plaintext password against an Argon2id hash using constant-time comparison.
    Returns False if hash format is invalid or mismatch occurs.
    """
    if not hashed_password:
        return False
    try:
        return pwd_hasher.verify(hashed_password, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(hashed_password: str) -> bool:
    """Checks whether the password hash needs to be upgraded to current parameters."""
    try:
        return pwd_hasher.check_needs_rehash(hashed_password)
    except Exception:
        return True


# ---------------------------------------------------------------------------
# 2. NIST SP 800-63B Password Policy and Screening
# ---------------------------------------------------------------------------
# Common/compromised password blocklist (top breached passwords & college patterns)
COMMON_PASSWORDS_BLOCKLIST: Set[str] = {
    "password1234",
    "password12345",
    "123456789012",
    "1234567890123",
    "qwertyuiopas",
    "administrator",
    "changeme1234",
    "welcome12345",
    "college12345",
    "ecoplan12345",
    "sustainable1",
    "student12345",
    "faculty12345",
    "greenfield12",
    "iloveyou1234",
    "letmein12345",
    "trustnoone12",
    "sunshine1234",
    "princess1234",
    "football1234",
    "monkey123456",
    "dragon123456",
    "superman1234",
    "master123456",
    "default12345",
}


def validate_password_strength(password: str) -> Tuple[bool, Optional[str]]:
    """
    Validates password strength according to NIST SP 800-63B:
    - Minimum length 12 characters (passphrases encouraged).
    - Maximum length 128 characters.
    - No arbitrary mandatory composition rules.
    - Compromised and easily guessable pattern screening.
    """
    if not password or len(password) < 12:
        return (
            False,
            "Password must be at least 12 characters long. A passphrase of 3 to 4 words is recommended.",
        )
    if len(password) > 128:
        return False, "Password must not exceed 128 characters."

    cleaned = password.lower().strip()
    if cleaned in COMMON_PASSWORDS_BLOCKLIST:
        return (
            False,
            "This password is too common or easily guessed. Please choose a longer, unique passphrase.",
        )

    # Check for excessive repetition (e.g., 'aaaaaaaaaaaa')
    if len(set(cleaned)) < 3:
        return False, "Password cannot consist of a single repeated character."

    return True, None


# ---------------------------------------------------------------------------
# 3. Short-Lived Access Tokens (PyJWT HS256)
# ---------------------------------------------------------------------------
def create_access_token(
    subject: Union[str, int],
    claims: Optional[Dict[str, Any]] = None,
    expires_delta: Optional[timedelta] = None,
) -> str:
    """
    Generates a cryptographically signed JWT access token using PyJWT.
    Claims include sub, iss, aud, iat, exp, nbf, and jti.
    """
    now = datetime.now(timezone.utc)
    expire = now + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )

    payload: Dict[str, Any] = {
        "sub": str(subject),
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "jti": secrets.token_hex(16),
    }
    if claims:
        payload.update(claims)

    return jwt.encode(
        payload,
        settings.SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


def decode_access_token(token: str) -> Dict[str, Any]:
    """
    Decodes and validates a JWT access token.
    Enforces signature, expiration, audience, and issuer matching.
    """
    try:
        return jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            issuer=settings.JWT_ISSUER,
            audience=settings.JWT_AUDIENCE,
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
        )
    except jwt.ExpiredSignatureError:
        raise ValueError("Token has expired")
    except jwt.InvalidTokenError as e:
        raise ValueError(f"Invalid token: {str(e)}")


# ---------------------------------------------------------------------------
# 4. Refresh Token Utilities (High-Entropy Secret + SHA-256 Hashing)
# ---------------------------------------------------------------------------
def generate_refresh_token_secret() -> str:
    """Generates 256 bits of cryptographic entropy for refresh token secret."""
    return secrets.token_urlsafe(32)


def hash_refresh_token(secret: str) -> str:
    """Computes SHA-256 hex digest of refresh token secret for database storage."""
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# 4b. Invitation Token Utilities (256-bit Entropy + SHA-256 Hashing)
# ---------------------------------------------------------------------------
def generate_invitation_token() -> str:
    """Generates 256 bits of cryptographic entropy for invitation tokens."""
    return secrets.token_urlsafe(32)


def hash_invitation_token(token: str) -> str:
    """Computes SHA-256 hex digest of invitation token for secure database storage."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# 5. Symmetric AES-256-GCM Grace Window Replacement Token Encryption
# ---------------------------------------------------------------------------
def _get_encryption_key(key_override: Optional[bytes] = None) -> bytes:
    """Derives a consistent 32-byte binary key for AES-256-GCM."""
    if key_override:
        if len(key_override) == 32:
            return key_override
        return hashlib.sha256(key_override).digest()

    raw_key = settings.TOKEN_ENCRYPTION_KEY.encode("utf-8")
    if len(raw_key) == 32:
        return raw_key
    return hashlib.sha256(raw_key).digest()


def encrypt_replacement_token(
    token_secret: str,
    key_override: Optional[bytes] = None,
) -> str:
    """
    Symmetrically encrypts a replacement refresh token secret using AES-256-GCM.
    Returns URL-safe base64 string combining 12-byte nonce, ciphertext, and 16-byte auth tag.
    The encryption key is held outside the database in server memory/environment.
    """
    key = _get_encryption_key(key_override)
    aesgcm = AESGCM(key)
    nonce = secrets.token_bytes(12)  # 96-bit nonce
    ciphertext = aesgcm.encrypt(nonce, token_secret.encode("utf-8"), None)
    combined = nonce + ciphertext
    return base64.urlsafe_b64encode(combined).decode("utf-8")


def decrypt_replacement_token(
    encrypted_payload: str,
    key_override: Optional[bytes] = None,
) -> str:
    """
    Decrypts and authenticates an AES-256-GCM encrypted replacement refresh token secret.
    Raises ValueError if payload is corrupted or authentication tag fails.
    """
    key = _get_encryption_key(key_override)
    aesgcm = AESGCM(key)
    try:
        combined = base64.urlsafe_b64decode(encrypted_payload.encode("utf-8"))
        if len(combined) < 28:  # 12 bytes nonce + 16 bytes auth tag minimum
            raise ValueError("Corrupted encrypted payload length")
        nonce = combined[:12]
        ciphertext = combined[12:]
        plaintext = aesgcm.decrypt(nonce, ciphertext, None)
        return plaintext.decode("utf-8")
    except Exception as e:
        raise ValueError(f"Failed to decrypt replacement token: {str(e)}")

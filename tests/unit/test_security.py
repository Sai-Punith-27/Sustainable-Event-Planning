"""
Unit tests for core cryptographic and security utilities (Phase 4.1.1).
Tests:
- NIST SP 800-63B password validation and blocklist screening
- Argon2id password hashing and constant-time verification
- PyJWT short-lived access token generation, decoding, and signature verification
- High-entropy refresh token secret generation and SHA-256 one-way hashing
- Symmetric AES-256-GCM encryption/decryption for concurrent grace window replacement tokens
"""

from datetime import timedelta
import pytest
from backend.app.core.config import settings
from backend.app.core.security import (
    create_access_token,
    decode_access_token,
    decrypt_replacement_token,
    encrypt_replacement_token,
    generate_refresh_token_secret,
    hash_password,
    hash_refresh_token,
    needs_rehash,
    validate_password_strength,
    verify_password,
)


class TestPasswordValidation:
    """Tests NIST SP 800-63B password strength validation."""

    def test_rejects_passwords_under_12_characters(self):
        is_valid, msg = validate_password_strength("Short123!")
        assert not is_valid
        assert "at least 12 characters" in msg

    def test_rejects_passwords_over_128_characters(self):
        is_valid, msg = validate_password_strength("a" * 129)
        assert not is_valid
        assert "exceed 128 characters" in msg

    def test_rejects_common_blocklisted_passwords(self):
        for common_pw in ["password12345", "administrator", "college12345", "ecoplan12345"]:
            is_valid, msg = validate_password_strength(common_pw)
            assert not is_valid
            assert "too common" in msg

    def test_rejects_monotonous_character_repetition(self):
        is_valid, msg = validate_password_strength("aaaaaaaaaaaaaaaa")
        assert not is_valid
        assert "single repeated character" in msg

    def test_accepts_strong_passphrase_without_arbitrary_composition_rules(self):
        # NIST compliant: long natural language passphrases are accepted
        valid_passphrases = [
            "correct horse battery staple",
            "green-campus-event-2026",
            "sustainable planning assistant",
            "V4lid!StrongP@ssw0rd#2026",
        ]
        for pw in valid_passphrases:
            is_valid, msg = validate_password_strength(pw)
            assert is_valid, f"Expected '{pw}' to be valid, got: {msg}"
            assert msg is None


class TestArgon2idHashing:
    """Tests Argon2id hashing and verification."""

    def test_hash_format_and_verification(self):
        password = "correct horse battery staple"
        hashed = hash_password(password)

        assert hashed.startswith("$argon2id$")
        assert "m=65536,t=3,p=4" in hashed
        assert verify_password(password, hashed)
        assert not verify_password("wrong password", hashed)
        assert not verify_password("", hashed)

    def test_verification_handles_malformed_hashes_safely(self):
        assert not verify_password("any_password", "not_a_valid_hash")
        assert not verify_password("any_password", "")
        assert not verify_password("any_password", None)

    def test_needs_rehash_detection(self):
        password = "test_password_123"
        hashed = hash_password(password)
        # Freshly hashed with current parameters should not need rehash
        assert not needs_rehash(hashed)
        # Malformed or outdated hash signals rehash needed
        assert needs_rehash("$argon2i$v=19$m=4096,t=1,p=1$fake$fake")


class TestPyJWTAccessTokens:
    """Tests PyJWT token generation and claims enforcement."""

    def test_create_and_decode_valid_access_token(self):
        user_id = 42
        token = create_access_token(
            subject=user_id,
            claims={"email": "organizer@college.edu"},
        )
        assert isinstance(token, str)

        payload = decode_access_token(token)
        assert payload["sub"] == "42"
        assert payload["email"] == "organizer@college.edu"
        assert payload["iss"] == settings.JWT_ISSUER
        assert payload["aud"] == settings.JWT_AUDIENCE
        assert "exp" in payload
        assert "iat" in payload
        assert "jti" in payload

    def test_expired_token_raises_value_error(self):
        token = create_access_token(
            subject=1,
            expires_delta=timedelta(seconds=-10),  # Already expired
        )
        with pytest.raises(ValueError, match="Token has expired"):
            decode_access_token(token)

    def test_tampered_token_signature_rejected(self):
        token = create_access_token(subject=1)
        tampered = token[:-5] + "XXXXX"
        with pytest.raises(ValueError, match="Invalid token"):
            decode_access_token(tampered)


class TestRefreshTokenUtilities:
    """Tests high-entropy refresh token generation and SHA-256 hashing."""

    def test_generate_refresh_token_secret(self):
        secret1 = generate_refresh_token_secret()
        secret2 = generate_refresh_token_secret()

        assert len(secret1) >= 40  # 32 bytes base64-encoded
        assert secret1 != secret2

    def test_hash_refresh_token_is_deterministic_and_one_way(self):
        secret = "test_refresh_token_secret_value_12345"
        h1 = hash_refresh_token(secret)
        h2 = hash_refresh_token(secret)

        assert h1 == h2
        assert len(h1) == 64  # SHA-256 hex string length
        assert h1 != secret


class TestAESGCMReplacementEncryption:
    """Tests symmetric AES-256-GCM replacement token encryption for the grace window."""

    def test_encrypt_and_decrypt_replacement_token(self):
        secret = generate_refresh_token_secret()
        encrypted = encrypt_replacement_token(secret)

        assert isinstance(encrypted, str)
        assert encrypted != secret

        decrypted = decrypt_replacement_token(encrypted)
        assert decrypted == secret

    def test_corrupted_payload_fails_gracefully(self):
        with pytest.raises(ValueError, match="Failed to decrypt"):
            decrypt_replacement_token("corrupted_base64_payload")

    def test_tampered_ciphertext_fails_auth_tag(self):
        secret = generate_refresh_token_secret()
        encrypted = encrypt_replacement_token(secret)
        # Flip characters in ciphertext
        tampered = encrypted[:-4] + "AAAA"
        with pytest.raises(ValueError, match="Failed to decrypt"):
            decrypt_replacement_token(tampered)

"""
Unit tests for AuthService (Phase 4.1.1).
Tests:
- Authentication with constant-time password verification & timing attack mitigation
- Progressive delay, account lockout, and rate limiting
- Dual-token session issuance and SHA-256 token hashing
- Token rotation with AES-256-GCM 10-second grace window for concurrent requests
- Replay attack detection and immediate token family revocation
- Session revocation on logout
"""

import time
from datetime import datetime, timedelta, timezone
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.core.config import settings
from backend.app.core.database import Base
from backend.app.core.security import decode_access_token, hash_password, hash_refresh_token
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.token import RefreshToken
from backend.app.models.user import User
from backend.app.services.auth_service import (
    AuthService,
    _ensure_utc,
    _ip_failures,
    _pair_failures,
)


@pytest.fixture
def auth_db() -> Session:
    """Creates a fresh, isolated in-memory SQLite database for AuthService testing."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def service() -> AuthService:
    """Yields a fresh AuthService instance with cleared tracking."""
    _pair_failures.clear()
    _ip_failures.clear()
    return AuthService()


@pytest.fixture
def test_user(auth_db: Session) -> User:
    """Seeds a test user with a known password."""
    user = User(
        email="organizer@college.edu",
        hashed_password=hash_password("valid_secure_passphrase_2026"),
        full_name="College Organizer",
        is_active=True,
        is_verified=True,
        failed_login_attempts=0,
    )
    auth_db.add(user)
    auth_db.commit()
    auth_db.refresh(user)
    return user


class TestAuthServiceAuthentication:
    """Tests user authentication logic, rate limiting, and lockouts."""

    def test_authenticate_success(self, service: AuthService, auth_db: Session, test_user: User):
        user = service.authenticate_user(
            db=auth_db,
            email="organizer@college.edu",
            password="valid_secure_passphrase_2026",
            client_ip="127.0.0.1",
        )
        assert user.id == test_user.id
        assert user.failed_login_attempts == 0
        assert user.lockout_until is None

    def test_authenticate_inactive_user_raises_403(
        self, service: AuthService, auth_db: Session, test_user: User
    ):
        test_user.is_active = False
        auth_db.commit()

        with pytest.raises(HTTPException) as exc_info:
            service.authenticate_user(
                db=auth_db,
                email="organizer@college.edu",
                password="valid_secure_passphrase_2026",
                client_ip="127.0.0.1",
            )
        assert exc_info.value.status_code == 403
        assert "deactivated" in exc_info.value.detail

    def test_authenticate_wrong_password_increments_failed_attempts(
        self, service: AuthService, auth_db: Session, test_user: User
    ):
        with pytest.raises(HTTPException) as exc_info:
            service.authenticate_user(
                db=auth_db,
                email="organizer@college.edu",
                password="wrong_password_attempt",
                client_ip="127.0.0.1",
            )
        assert exc_info.value.status_code == 401
        assert "Invalid email or password" in exc_info.value.detail

        auth_db.refresh(test_user)
        assert test_user.failed_login_attempts == 1

    def test_bounded_pair_throttling_without_account_lockout_dos(
        self, service: AuthService, auth_db: Session, test_user: User, monkeypatch
    ):
        """
        Verifies that repeated failed attempts from an attacker IP throttle only that
        (IP, email) pair and do NOT lock out the legitimate user on a different IP.
        Also verifies progressive delays: 0s for attempts 1-3, 1s on attempt 4, 2s on attempt 5.
        """
        delays_injected = []
        monkeypatch.setattr("time.sleep", lambda s: delays_injected.append(s))

        attacker_ip = "198.51.100.5"
        legitimate_ip = "192.168.1.100"

        # Attempt 1: Immediate (0s delay), returns 401
        with pytest.raises(HTTPException) as exc:
            service.authenticate_user(db=auth_db, email="organizer@college.edu", password="bad1", client_ip=attacker_ip)
        assert exc.value.status_code == 401
        assert len(delays_injected) == 0

        # Attempt 2: Immediate (0s delay), returns 401
        with pytest.raises(HTTPException):
            service.authenticate_user(db=auth_db, email="organizer@college.edu", password="bad2", client_ip=attacker_ip)
        assert len(delays_injected) == 0

        # Attempt 3: Immediate (0s delay), returns 401
        with pytest.raises(HTTPException):
            service.authenticate_user(db=auth_db, email="organizer@college.edu", password="bad3", client_ip=attacker_ip)
        assert len(delays_injected) == 0

        # Attempt 4: Progressive delay (1.0s), returns 401
        with pytest.raises(HTTPException):
            service.authenticate_user(db=auth_db, email="organizer@college.edu", password="bad4", client_ip=attacker_ip)
        assert delays_injected == [1.0]

        # Attempt 5: Progressive delay (2.0s), returns 401
        with pytest.raises(HTTPException):
            service.authenticate_user(db=auth_db, email="organizer@college.edu", password="bad5", client_ip=attacker_ip)
        assert delays_injected == [1.0, 2.0]

        # 6th attempt from attacker_ip for that account triggers 30s cooldown with HTTP 429
        with pytest.raises(HTTPException) as exc_throttled:
            service.authenticate_user(
                db=auth_db,
                email="organizer@college.edu",
                password="wrong_password",
                client_ip=attacker_ip,
            )
        assert exc_throttled.value.status_code == 429
        assert "Cooldown active" in exc_throttled.value.detail

        # Concurrently, the legitimate user on legitimate_ip logs in with correct password:
        # MUST SUCCEED (Zero Account-Lockout DoS)!
        user = service.authenticate_user(
            db=auth_db,
            email="organizer@college.edu",
            password="valid_secure_passphrase_2026",
            client_ip=legitimate_ip,
        )
        assert user.id == test_user.id
        assert user.failed_login_attempts == 0

    def test_ip_sliding_window_throttles_after_10_attempts_across_accounts(
        self, service: AuthService, auth_db: Session, monkeypatch
    ):
        """Verifies ADR-01 limit of 10 failed login attempts per minute from a single IP."""
        monkeypatch.setattr("time.sleep", lambda s: None)
        spraying_ip = "198.51.100.99"

        # Attacker sprays 10 different accounts from the same IP
        for i in range(10):
            with pytest.raises(HTTPException) as exc:
                service.authenticate_user(
                    db=auth_db,
                    email=f"user_{i}@college.edu",
                    password="bad_password",
                    client_ip=spraying_ip,
                )
            assert exc.value.status_code == 401

        # 11th attempt from that IP triggers 429 across all accounts
        with pytest.raises(HTTPException) as exc_ip:
            service.authenticate_user(
                db=auth_db,
                email="another_user@college.edu",
                password="bad_password",
                client_ip=spraying_ip,
            )
        assert exc_ip.value.status_code == 429
        assert "Too many failed login attempts from this IP address across accounts" in exc_ip.value.detail

    def test_bounded_memory_capacity(self, service: AuthService, auth_db: Session):
        """Verifies that expired tracking entries are evicted and total capacity is bounded."""
        now = time.time()
        # Seed expired entries (older than 900s)
        for i in range(50):
            _pair_failures[(f"10.0.0.{i}", "test@college.edu")] = [now - 1000.0]

        # Trigger rate limit check which invokes _bound_memory
        service._check_rate_limit("192.168.1.1", "test@college.edu")

        # All 50 expired entries must be pruned
        assert len(_pair_failures) == 0

    def test_authenticate_nonexistent_user_runs_constant_time_dummy_and_raises_401(
        self, service: AuthService, auth_db: Session
    ):
        with pytest.raises(HTTPException) as exc_info:
            service.authenticate_user(
                db=auth_db,
                email="nobody@college.edu",
                password="some_random_password_attempt",
                client_ip="127.0.0.1",
            )
        assert exc_info.value.status_code == 401
        assert "Invalid email or password" in exc_info.value.detail


class TestAuthServiceSessionRotation:
    """Tests refresh token issuance, 10s grace window, and replay detection."""

    def test_create_session_tokens(
        self, service: AuthService, auth_db: Session, test_user: User
    ):
        access_token, refresh_secret, expires_in = service.create_session_tokens(
            db=auth_db,
            user=test_user,
        )

        assert isinstance(access_token, str)
        assert isinstance(refresh_secret, str)
        assert expires_in == settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60

        token_hash = hash_refresh_token(refresh_secret)
        record = auth_db.query(RefreshToken).filter(RefreshToken.token_hash == token_hash).first()
        assert record is not None
        assert record.user_id == test_user.id
        assert not record.is_consumed
        assert not record.is_revoked

    def test_rotate_refresh_token_first_consumption(
        self, service: AuthService, auth_db: Session, test_user: User
    ):
        _, refresh_secret_1, _ = service.create_session_tokens(
            db=auth_db,
            user=test_user,
        )

        # Perform first rotation
        access_token_2, refresh_secret_2, _ = service.rotate_refresh_token(
            db=auth_db,
            refresh_token_secret=refresh_secret_1,
        )

        assert refresh_secret_2 != refresh_secret_1

        # Check old token state
        old_hash = hash_refresh_token(refresh_secret_1)
        old_record = auth_db.query(RefreshToken).filter(RefreshToken.token_hash == old_hash).first()
        assert old_record.is_consumed is True
        assert old_record.rotated_at is not None
        assert old_record.grace_expires_at is not None
        assert old_record.encrypted_replacement is not None

        # Check new token state
        new_hash = hash_refresh_token(refresh_secret_2)
        new_record = auth_db.query(RefreshToken).filter(RefreshToken.token_hash == new_hash).first()
        assert new_record.is_consumed is False
        assert new_record.family_id == old_record.family_id

    def test_concurrent_refresh_within_grace_window_recovers_replacement_safely(
        self, service: AuthService, auth_db: Session, test_user: User
    ):
        _, refresh_secret_1, _ = service.create_session_tokens(
            db=auth_db,
            user=test_user,
        )

        # First request rotates token
        access_token_2a, refresh_secret_2a, _ = service.rotate_refresh_token(
            db=auth_db,
            refresh_token_secret=refresh_secret_1,
        )

        # Concurrent request arrives with old token within the 10-second grace window
        access_token_2b, refresh_secret_2b, _ = service.rotate_refresh_token(
            db=auth_db,
            refresh_token_secret=refresh_secret_1,
        )

        # Concurrency safety: Returns the already issued replacement token secret
        assert refresh_secret_2b == refresh_secret_2a
        assert isinstance(access_token_2b, str)

        # Confirm token family is NOT revoked
        old_hash = hash_refresh_token(refresh_secret_1)
        old_record = auth_db.query(RefreshToken).filter(RefreshToken.token_hash == old_hash).first()
        assert old_record.is_revoked is False

    def test_replay_outside_grace_window_revokes_token_family(
        self, service: AuthService, auth_db: Session, test_user: User
    ):
        _, refresh_secret_1, _ = service.create_session_tokens(
            db=auth_db,
            user=test_user,
        )

        # Rotate token
        _, refresh_secret_2, _ = service.rotate_refresh_token(
            db=auth_db,
            refresh_token_secret=refresh_secret_1,
        )

        # Fast forward grace expiration past 10 seconds
        old_hash = hash_refresh_token(refresh_secret_1)
        old_record = auth_db.query(RefreshToken).filter(RefreshToken.token_hash == old_hash).first()
        old_record.grace_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        auth_db.commit()

        # Replay attempt with old token after grace expiration
        with pytest.raises(HTTPException) as exc_info:
            service.rotate_refresh_token(
                db=auth_db,
                refresh_token_secret=refresh_secret_1,
            )
        assert exc_info.value.status_code == 401
        assert "replay detected" in exc_info.value.detail

        # Entire family must now be revoked
        new_hash = hash_refresh_token(refresh_secret_2)
        new_record = auth_db.query(RefreshToken).filter(RefreshToken.token_hash == new_hash).first()
        assert new_record.is_revoked is True

    def test_revoke_session_on_logout(
        self, service: AuthService, auth_db: Session, test_user: User
    ):
        _, refresh_secret, _ = service.create_session_tokens(
            db=auth_db,
            user=test_user,
        )

        token_hash = hash_refresh_token(refresh_secret)
        record = auth_db.query(RefreshToken).filter(RefreshToken.token_hash == token_hash).first()
        assert record.is_revoked is False

        # Logout
        service.revoke_session(db=auth_db, refresh_token_secret=refresh_secret)

        auth_db.refresh(record)
        assert record.is_revoked is True

    def test_concurrent_refresh_grace_window_preserves_and_updates_membership_claims(
        self, service: AuthService, auth_db: Session, test_user: User
    ):
        """Regression test: verifies access tokens issued during the 10s grace window
        contain up-to-date membership_id, role, and mv claims, and immediately reflect
        membership_version changes without issuing stale claims."""
        # 1. Setup institution and active membership (mv = 1)
        inst = Institution(name="Engineering College", slug="eng-college", is_active=True)
        auth_db.add(inst)
        auth_db.commit()

        membership = InstitutionMembership(
            user_id=test_user.id,
            institution_id=inst.id,
            role="STUDENT_ORGANIZER",
            status="ACTIVE",
            membership_version=1,
        )
        auth_db.add(membership)
        auth_db.commit()

        # 2. Login / initial token issuance
        access_token_1, refresh_secret_1, _ = service.create_session_tokens(
            db=auth_db,
            user=test_user,
        )
        claims_1 = decode_access_token(access_token_1)
        assert claims_1["membership_id"] == membership.id
        assert claims_1["role"] == "STUDENT_ORGANIZER"
        assert claims_1["mv"] == 1

        # 3. First request consumes refresh token 1 and rotates
        access_token_2a, refresh_secret_2a, _ = service.rotate_refresh_token(
            db=auth_db,
            refresh_token_secret=refresh_secret_1,
        )
        claims_2a = decode_access_token(access_token_2a)
        assert claims_2a["membership_id"] == membership.id
        assert claims_2a["role"] == "STUDENT_ORGANIZER"
        assert claims_2a["mv"] == 1

        # 4. Concurrent request arrives within the 10-second grace window with old token
        access_token_2b, refresh_secret_2b, _ = service.rotate_refresh_token(
            db=auth_db,
            refresh_token_secret=refresh_secret_1,
        )
        assert refresh_secret_2b == refresh_secret_2a
        claims_2b = decode_access_token(access_token_2b)
        # CRITICAL: Grace-window token MUST contain full membership claims
        assert claims_2b["membership_id"] == membership.id
        assert claims_2b["role"] == "STUDENT_ORGANIZER"
        assert claims_2b["mv"] == 1

        # 5. Role upgrade / permission change occurs during the grace window (bump mv to 2)
        membership.role = "FACULTY"
        membership.membership_version = 2
        auth_db.commit()

        # 6. Another concurrent request arrives within the grace window
        access_token_2c, refresh_secret_2c, _ = service.rotate_refresh_token(
            db=auth_db,
            refresh_token_secret=refresh_secret_1,
        )
        assert refresh_secret_2c == refresh_secret_2a
        claims_2c = decode_access_token(access_token_2c)
        # MUST reflect the updated role and membership_version, NEVER stale claims!
        assert claims_2c["membership_id"] == membership.id
        assert claims_2c["role"] == "FACULTY"
        assert claims_2c["mv"] == 2

    def test_concurrent_refresh_grace_window_omits_claims_when_membership_suspended(
        self, service: AuthService, auth_db: Session, test_user: User
    ):
        """Regression test: verifies that if a membership is suspended during the grace window,
        the newly issued token omits active membership claims rather than granting stale access."""
        inst = Institution(name="Science College", slug="sci-college", is_active=True)
        auth_db.add(inst)
        auth_db.commit()

        membership = InstitutionMembership(
            user_id=test_user.id,
            institution_id=inst.id,
            role="STUDENT_ORGANIZER",
            status="ACTIVE",
            membership_version=1,
        )
        auth_db.add(membership)
        auth_db.commit()

        # Initial session
        _, refresh_secret_1, _ = service.create_session_tokens(
            db=auth_db,
            user=test_user,
        )

        # First rotation
        _, refresh_secret_2a, _ = service.rotate_refresh_token(
            db=auth_db,
            refresh_token_secret=refresh_secret_1,
        )

        # Suspend membership during grace window
        membership.status = "SUSPENDED"
        membership.membership_version = 2
        auth_db.commit()

        # Concurrent request within grace window
        access_token_2b, refresh_secret_2b, _ = service.rotate_refresh_token(
            db=auth_db,
            refresh_token_secret=refresh_secret_1,
        )
        assert refresh_secret_2b == refresh_secret_2a
        claims_2b = decode_access_token(access_token_2b)
        assert "membership_id" not in claims_2b
        assert "role" not in claims_2b
        assert "mv" not in claims_2b
        assert claims_2b["email"] == test_user.email

    def test_refresh_token_multiple_active_memberships_requires_explicit_context(
        self, service: AuthService, auth_db: Session, test_user: User
    ):
        """Verifies that if user holds multiple active memberships, rotation raises 400
        requiring explicit institution context rather than arbitrarily guessing."""
        inst1 = Institution(name="College A", slug="col-a", is_active=True)
        inst2 = Institution(name="College B", slug="col-b", is_active=True)
        auth_db.add_all([inst1, inst2])
        auth_db.commit()

        m1 = InstitutionMembership(
            user_id=test_user.id,
            institution_id=inst1.id,
            role="STUDENT_ORGANIZER",
            status="ACTIVE",
            membership_version=1,
        )
        auth_db.add(m1)
        auth_db.commit()

        _, refresh_secret, _ = service.create_session_tokens(db=auth_db, user=test_user)

        # Now add second active membership
        m2 = InstitutionMembership(
            user_id=test_user.id,
            institution_id=inst2.id,
            role="FACULTY",
            status="ACTIVE",
            membership_version=1,
        )
        auth_db.add(m2)
        auth_db.commit()

        # Attempting to refresh should raise 400
        with pytest.raises(HTTPException) as exc_info:
            service.rotate_refresh_token(db=auth_db, refresh_token_secret=refresh_secret)
        assert exc_info.value.status_code == 400
        assert "Multiple active institution memberships found" in exc_info.value.detail

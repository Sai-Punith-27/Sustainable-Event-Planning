"""
Authentication and session lifecycle service for Phase 4.1.
Implements:
- Constant-time password verification with dummy hash timing attack protection
- Progressive delay and account lockout to mitigate brute force without enabling easy DoS
- In-memory sliding window per-IP rate limiting (for single-process deployment)
- Refresh token issuance with SHA-256 one-way hashing
- 10-second AES-256-GCM encrypted replacement grace window for zero-plaintext concurrent refresh
- Replay detection and token family revocation
- Cookie helpers for HttpOnly refresh tokens
"""

import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, Response, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.app.core.config import settings
from backend.app.core.security import (
    create_access_token,
    decrypt_replacement_token,
    encrypt_replacement_token,
    generate_refresh_token_secret,
    hash_password,
    hash_refresh_token,
    needs_rehash,
    verify_password,
)
from backend.app.models.token import RefreshToken
from backend.app.models.user import User

# Stable dummy hash with matching Argon2id parameters to equalize verification timing for non-existent users
DUMMY_ARGON2_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$XvC7PFsKPh6/vKY+c3/VSA$"
    "qJQWrZfXbAV8DMeSBhZ7XSvkPVUiJW4ZWl9Wgg6SzlA"
)

# In-memory sliding window trackers for bounded rate limiting (ADR-01 compliant)
# Key: (client_ip, email_lower) -> list of UNIX timestamps of failed attempts (15-min rolling window)
_pair_failures: Dict[Tuple[str, str], List[float]] = {}
# Key: client_ip -> list of UNIX timestamps of failed attempts across all accounts (1-min sliding window)
_ip_failures: Dict[str, List[float]] = {}

_IP_WINDOW_SECONDS = 60.0       # 1 minute sliding window per IP
_IP_MAX_FAILURES = 10          # Max 10 failed login attempts per minute from any single IP across all accounts
_PAIR_WINDOW_SECONDS = 900.0   # 15 minutes rolling window for (IP, email) pairs
_MAX_TRACKED_ENTRIES = 10000   # Bounded memory ceiling to prevent memory leak/exhaustion


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Ensures datetime is timezone-aware UTC for cross-database compatibility (PostgreSQL/SQLite)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _get_pair_cooldown_seconds(failure_count: int) -> float:
    """
    Computes cooldown duration according to ADR-01 tiered throttling:
    - 1-5 failures: No cooldown (handled by immediate responses and progressive delays)
    - 6th failure (5 prior failures): 30 seconds cooldown
    - 7th failure (6 prior failures): 2 minutes (120s) cooldown
    - 8+ failures (>=7 prior failures): 15 minutes (900s) cooldown
    """
    if failure_count < 5:
        return 0.0
    elif failure_count == 5:
        return 30.0
    elif failure_count == 6:
        return 120.0
    else:
        return 900.0


class AuthService:
    """
    Service handling core authentication, rate limiting, and session rotation.
    Employs ADR-01 compliant bounded (IP, email)-pair and per-IP sliding windows:
    - 1-3 failures: Immediate 401 response
    - 4-5 failures: Progressive 1-2s server-side sleep delay
    - 6+ failures: Temporary exponential cooldown (30s, 2m, 15m) strictly on that (IP, email)
    - IP sliding window: Max 10 failed attempts per minute across all accounts
    - Bounded memory usage: Caps dictionary capacity at 10,000 entries
    - Zero global account lockout (legitimate users on other IPs are never blocked)
    """

    def _bound_memory(self, now: float) -> None:
        """Prunes expired entries and caps dictionary sizes to guarantee bounded memory usage."""
        # 1. Prune and bound _pair_failures
        pair_cutoff = now - _PAIR_WINDOW_SECONDS
        dead_pairs = [k for k, v in _pair_failures.items() if not [ts for ts in v if ts > pair_cutoff]]
        for k in dead_pairs:
            del _pair_failures[k]

        while len(_pair_failures) > _MAX_TRACKED_ENTRIES:
            _pair_failures.pop(next(iter(_pair_failures)))

        # 2. Prune and bound _ip_failures
        ip_cutoff = now - _IP_WINDOW_SECONDS
        dead_ips = [k for k, v in _ip_failures.items() if not [ts for ts in v if ts > ip_cutoff]]
        for k in dead_ips:
            del _ip_failures[k]

        while len(_ip_failures) > _MAX_TRACKED_ENTRIES:
            _ip_failures.pop(next(iter(_ip_failures)))

    def _check_rate_limit(self, client_ip: str, email: str) -> None:
        """
        Enforces ADR-01 bounded IP-level sliding window and (IP, email) pair cooldown.
        Note: Suitable for single-process deployment. In distributed multi-worker
        deployments, this should be backed by a centralized Redis instance.
        """
        now = time.time()
        self._bound_memory(now)

        # 1. IP-Level Sliding Window: Max 10 failed attempts per minute across all accounts
        if client_ip in _ip_failures:
            _ip_failures[client_ip] = [ts for ts in _ip_failures[client_ip] if ts > (now - _IP_WINDOW_SECONDS)]
            if len(_ip_failures[client_ip]) >= _IP_MAX_FAILURES:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many failed login attempts from this IP address across accounts. Please wait 1 minute before retrying.",
                )

        # 2. (IP, Email) Pair Cooldown Throttling (6+ failures)
        pair_key = (client_ip, email)
        if pair_key in _pair_failures:
            _pair_failures[pair_key] = [ts for ts in _pair_failures[pair_key] if ts > (now - _PAIR_WINDOW_SECONDS)]
            failures = len(_pair_failures[pair_key])
            if failures >= 5:
                cooldown = _get_pair_cooldown_seconds(failures)
                last_failure = _pair_failures[pair_key][-1]
                elapsed = now - last_failure
                if elapsed < cooldown:
                    remaining_secs = int(cooldown - elapsed)
                    if remaining_secs >= 60:
                        mins = max(1, remaining_secs // 60)
                        msg = f"Too many failed login attempts for this account from your IP. Cooldown active for {mins} minute(s)."
                    else:
                        msg = f"Too many failed login attempts for this account from your IP. Cooldown active for {remaining_secs} second(s)."
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail=msg,
                    )

    def _apply_progressive_delay(self, client_ip: str, email: str) -> None:
        """
        ADR-01 Progressive delay architecture:
        - 1-3 failures: Immediate response (0s delay)
        - 4 failures (prior=3): 1.0s server-side sleep delay
        - 5 failures (prior=4): 2.0s server-side sleep delay
        """
        pair_key = (client_ip, email)
        prior_failures = len(_pair_failures.get(pair_key, []))
        if prior_failures == 3:
            time.sleep(1.0)
        elif prior_failures == 4:
            time.sleep(2.0)

    def _record_failure(self, client_ip: str, email: str) -> None:
        """Records a failed login timestamp for the (IP, email) pair and IP."""
        now = time.time()
        pair_key = (client_ip, email)
        if pair_key not in _pair_failures:
            _pair_failures[pair_key] = []
        _pair_failures[pair_key].append(now)

        if client_ip not in _ip_failures:
            _ip_failures[client_ip] = []
        _ip_failures[client_ip].append(now)

    def _clear_success(self, client_ip: str, email: str) -> None:
        """Clears (IP, email) failure history upon successful authentication."""
        pair_key = (client_ip, email)
        if pair_key in _pair_failures:
            del _pair_failures[pair_key]

    def authenticate_user(
        self,
        db: Session,
        email: str,
        password: str,
        client_ip: str = "127.0.0.1",
    ) -> User:
        """
        Authenticates a user via email and password with constant-time verification,
        progressive throttling delays, and bounded (IP, email)-pair rate limiting.
        Prevents account-lockout denial-of-service vulnerabilities.
        """
        clean_email = email.lower().strip()

        # 1. Pre-check bounded (IP, email)-pair cooldown and IP sliding window limits
        self._check_rate_limit(client_ip, clean_email)

        # 2. Apply progressive delay for 4th and 5th failed attempts
        self._apply_progressive_delay(client_ip, clean_email)

        user = db.query(User).filter(func.lower(User.email) == clean_email).first()

        # 3. If user does not exist, run dummy verification to prevent timing oracle
        if not user:
            verify_password(password, DUMMY_ARGON2_HASH)
            self._record_failure(client_ip, clean_email)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )

        # 4. Verify password
        is_valid = verify_password(password, user.hashed_password)
        if not is_valid:
            user.failed_login_attempts += 1
            db.commit()
            self._record_failure(client_ip, clean_email)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )

        # 5. Check active account status
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account is deactivated. Please contact your college administrator.",
            )

        # 6. Successful authentication: reset failed attempts & clear pair throttling
        user.failed_login_attempts = 0
        user.lockout_until = None

        # 7. Seamless password hash upgrade if cost parameters changed
        if needs_rehash(user.hashed_password):
            user.hashed_password = hash_password(password)

        db.commit()
        self._clear_success(client_ip, clean_email)
        return user

    def resolve_membership_claims(self, db: Session, user: User) -> Dict[str, Any]:
        """
        Authoritatively resolves active institution membership claims for access token generation.

        Rules:
        - If user holds 0 active memberships: returns {"email": user.email}.
        - If user holds 1 active membership: returns {"email": user.email, "membership_id": m.id, "role": m.role, "mv": m.membership_version}.
        - If user holds >1 active memberships: raises HTTP 400 Bad Request requiring explicit institution context.
        """
        from backend.app.models.membership import InstitutionMembership

        active_memberships = (
            db.query(InstitutionMembership)
            .filter(
                InstitutionMembership.user_id == user.id,
                InstitutionMembership.status == "ACTIVE",
            )
            .all()
        )

        claims: Dict[str, Any] = {"email": user.email}
        if len(active_memberships) == 1:
            m = active_memberships[0]
            claims.update(
                {
                    "membership_id": m.id,
                    "role": m.role,
                    "mv": m.membership_version,
                }
            )
        elif len(active_memberships) > 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Multiple active institution memberships found. Explicit institution context is required.",
            )

        return claims

    def create_session_tokens(
        self,
        db: Session,
        user: User,
        family_id: Optional[str] = None,
    ) -> Tuple[str, str, int]:
        """
        Creates a new session:
        - Issues short-lived PyJWT access token
        - Generates 256-bit high-entropy refresh token secret
        - Stores one-way SHA-256 hash in database
        Returns (access_token, refresh_secret, expires_in_seconds).
        """
        now = datetime.now(timezone.utc)
        family = family_id or str(uuid.uuid4())
        refresh_secret = generate_refresh_token_secret()
        token_hash = hash_refresh_token(refresh_secret)
        expires_at = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

        token_record = RefreshToken(
            user_id=user.id,
            family_id=family,
            token_hash=token_hash,
            expires_at=expires_at,
            is_consumed=False,
            is_revoked=False,
        )
        db.add(token_record)

        # Authoritatively resolve active membership claims
        claims = self.resolve_membership_claims(db, user)
        access_token = create_access_token(
            subject=user.id,
            claims=claims,
        )
        db.commit()

        expires_in = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
        return access_token, refresh_secret, expires_in

    def rotate_refresh_token(
        self,
        db: Session,
        refresh_token_secret: str,
    ) -> Tuple[str, str, int]:
        """
        Performs dual-token refresh with rotation and replay detection:
        - If active: marks consumed, encrypts replacement secret using AES-256-GCM,
          sets 10s grace window, and issues new token family member.
        - If already consumed within 10s grace window: decrypts encrypted replacement secret
          and returns active session safely (preventing false replay errors on concurrent requests).
        - If presented outside grace window or revoked: revokes entire token family immediately.
        """
        incoming_hash = hash_refresh_token(refresh_token_secret)
        token_record = (
            db.query(RefreshToken)
            .filter(RefreshToken.token_hash == incoming_hash)
            .first()
        )

        if not token_record:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or unrecognized refresh token",
            )

        now = datetime.now(timezone.utc)

        # 1. Check if token family was already revoked
        if token_record.is_revoked:
            self._revoke_family(db, token_record.family_id)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session has been revoked. Please log in again.",
            )

        # 2. Check token expiration
        token_expires = _ensure_utc(token_record.expires_at)
        if token_expires and token_expires < now:
            token_record.is_revoked = True
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token has expired. Please log in again.",
            )

        # 3. Check if token was already consumed
        if token_record.is_consumed:
            # Check 10-second grace window for concurrent requests
            grace_expires = _ensure_utc(token_record.grace_expires_at)
            if grace_expires and now <= grace_expires:
                if token_record.encrypted_replacement:
                    try:
                        replacement_secret = decrypt_replacement_token(
                            token_record.encrypted_replacement
                        )
                    except Exception:
                        # If decryption fails for any reason, fall through to replay detection
                        replacement_secret = None

                    if replacement_secret:
                        user = db.query(User).filter(User.id == token_record.user_id).first()
                        if not user or not user.is_active:
                            raise HTTPException(
                                status_code=status.HTTP_401_UNAUTHORIZED,
                                detail="User account is inactive or not found",
                            )
                        claims = self.resolve_membership_claims(db, user)
                        access_token = create_access_token(
                            subject=user.id,
                            claims=claims,
                        )
                        expires_in = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
                        return access_token, replacement_secret, expires_in

            # Outside grace window: REPLAY ATTACK! Revoke entire token family
            self._revoke_family(db, token_record.family_id)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token replay detected. All active sessions in this family have been terminated.",
            )

        # 4. First-time consumption: standard rotation
        token_record.is_consumed = True
        token_record.rotated_at = now
        token_record.grace_expires_at = now + timedelta(seconds=10)

        # Generate replacement secret
        new_secret = generate_refresh_token_secret()
        new_hash = hash_refresh_token(new_secret)

        # Encrypt replacement secret using AES-256-GCM for safe grace window recovery
        token_record.encrypted_replacement = encrypt_replacement_token(new_secret)

        # Create new token record within the same family
        new_token_record = RefreshToken(
            user_id=token_record.user_id,
            family_id=token_record.family_id,
            token_hash=new_hash,
            expires_at=now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
            is_consumed=False,
            is_revoked=False,
        )
        db.add(new_token_record)

        user = db.query(User).filter(User.id == token_record.user_id).first()
        if not user or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User account is inactive or not found",
            )

        claims = self.resolve_membership_claims(db, user)
        access_token = create_access_token(
            subject=user.id,
            claims=claims,
        )
        db.commit()

        expires_in = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
        return access_token, new_secret, expires_in

    def _revoke_family(self, db: Session, family_id: str) -> None:
        """Revokes all tokens associated with a given family ID."""
        db.query(RefreshToken).filter(RefreshToken.family_id == family_id).update(
            {"is_revoked": True}
        )
        db.commit()

    def revoke_session(self, db: Session, refresh_token_secret: str) -> None:
        """Revokes the token family associated with the given refresh token secret (Logout)."""
        incoming_hash = hash_refresh_token(refresh_token_secret)
        token_record = (
            db.query(RefreshToken)
            .filter(RefreshToken.token_hash == incoming_hash)
            .first()
        )
        if token_record:
            self._revoke_family(db, token_record.family_id)

    def revoke_user_sessions(self, db: Session, user_id: int) -> None:
        """Revokes all active refresh token families for a user (e.g. on role change or suspension)."""
        db.query(RefreshToken).filter(RefreshToken.user_id == user_id).update(
            {"is_revoked": True}
        )
        db.commit()

    @staticmethod
    def set_refresh_cookie(response: Response, refresh_secret: str) -> None:
        """Configures the HttpOnly refresh token cookie on outgoing HTTP response."""
        response.set_cookie(
            key=settings.REFRESH_COOKIE_NAME,
            value=refresh_secret,
            httponly=True,
            samesite=settings.REFRESH_COOKIE_SAMESITE,
            secure=settings.REFRESH_COOKIE_SECURE,
            path=settings.REFRESH_COOKIE_PATH,
            max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        )

    @staticmethod
    def delete_refresh_cookie(response: Response) -> None:
        """Clears the HttpOnly refresh token cookie on logout."""
        response.delete_cookie(
            key=settings.REFRESH_COOKIE_NAME,
            path=settings.REFRESH_COOKIE_PATH,
        )


auth_service = AuthService()

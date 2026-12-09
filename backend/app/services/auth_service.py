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

import math
import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, Response, status
from sqlalchemy import func, inspect
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.core.config import settings
from backend.app.core.rate_limit import enforce_login_ip_rate_limit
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
# Protected by _auth_rate_lock for thread safety under AnyIO sync worker concurrency.
_auth_rate_lock = threading.Lock()
# Key: (client_ip, email_lower) -> list of UNIX timestamps of failed attempts
_pair_failures: Dict[Tuple[str, str], List[float]] = {}
# Key: client_ip -> list of UNIX timestamps of failed attempts across all accounts
_ip_failures: Dict[str, List[float]] = {}


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Ensures datetime is timezone-aware UTC for cross-database compatibility (PostgreSQL/SQLite)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _has_table(db: Session, table_name: str) -> bool:
    """Checks whether a physical table exists on real Engine/Connection binds."""
    bind = db.get_bind()
    if not isinstance(bind, (Engine, Connection)):
        return True
    return inspect(bind).has_table(table_name)


def _get_pair_cooldown_seconds(failure_count: int) -> float:
    """
    Computes cooldown duration according to ADR-01 tiered throttling:
    - Below LOGIN_RATE_LIMIT_MAX_ATTEMPTS: No cooldown (immediate/progressive delay)
    - At LOGIN_RATE_LIMIT_MAX_ATTEMPTS: Tier 1 cooldown
    - +1 failure: Tier 2 cooldown
    - +2 or more failures: Tier 3 cooldown
    """
    threshold = int(settings.LOGIN_RATE_LIMIT_MAX_ATTEMPTS)
    if failure_count < threshold:
        return 0.0
    elif failure_count == threshold:
        return float(settings.LOGIN_COOLDOWN_TIER1_SECONDS)
    elif failure_count == threshold + 1:
        return float(settings.LOGIN_COOLDOWN_TIER2_SECONDS)
    else:
        return float(settings.LOGIN_COOLDOWN_TIER3_SECONDS)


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

    def _bound_memory_locked(self, now: float) -> None:
        """Prunes expired entries and caps dictionary sizes under _auth_rate_lock."""
        pair_window = float(settings.LOGIN_PAIR_FAILURE_WINDOW_SECONDS)
        ip_window = float(settings.LOGIN_IP_FAILURE_WINDOW_SECONDS)
        max_entries = int(settings.RATE_LIMIT_MAX_TRACKED_KEYS)

        # 1. Prune and bound _pair_failures
        pair_cutoff = now - pair_window
        dead_pairs = [k for k, v in _pair_failures.items() if not [ts for ts in v if ts > pair_cutoff]]
        for k in dead_pairs:
            del _pair_failures[k]

        while len(_pair_failures) > max_entries:
            _pair_failures.pop(next(iter(_pair_failures)))

        # 2. Prune and bound _ip_failures
        ip_cutoff = now - ip_window
        dead_ips = [k for k, v in _ip_failures.items() if not [ts for ts in v if ts > ip_cutoff]]
        for k in dead_ips:
            del _ip_failures[k]

        while len(_ip_failures) > max_entries:
            _ip_failures.pop(next(iter(_ip_failures)))

    def _bound_memory(self, now: float) -> None:
        """Thread-safe wrapper to prune expired entries and bound tracking maps."""
        with _auth_rate_lock:
            self._bound_memory_locked(now)

    def _check_rate_limit(self, client_ip: str, email: str) -> None:
        """
        Enforces ADR-01 bounded IP-level sliding window and (IP, email) pair cooldown.
        Thread-safe for concurrent synchronous FastAPI worker threads.
        """
        if not getattr(settings, "RATE_LIMIT_ENABLED", True):
            return

        now = time.time()
        ip_window = float(settings.LOGIN_IP_FAILURE_WINDOW_SECONDS)
        ip_max_failures = int(settings.LOGIN_IP_MAX_FAILURES)
        pair_window = float(settings.LOGIN_PAIR_FAILURE_WINDOW_SECONDS)
        pair_threshold = int(settings.LOGIN_RATE_LIMIT_MAX_ATTEMPTS)

        with _auth_rate_lock:
            self._bound_memory_locked(now)

            # 1. IP-Level Sliding Window: Max failed attempts per minute across all accounts
            if client_ip in _ip_failures:
                _ip_failures[client_ip] = [
                    ts for ts in _ip_failures[client_ip] if ts > (now - ip_window)
                ]
                if len(_ip_failures[client_ip]) >= ip_max_failures:
                    oldest = _ip_failures[client_ip][0]
                    retry_after = max(1, int(math.ceil(ip_window - (now - oldest))))
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail=(
                            "Too many failed login attempts from this IP address across accounts. "
                            "Please wait 1 minute before retrying."
                        ),
                        headers={"Retry-After": str(retry_after)},
                    )

            # 2. (IP, Email) Pair Cooldown Throttling
            pair_key = (client_ip, email)
            if pair_key in _pair_failures:
                _pair_failures[pair_key] = [
                    ts for ts in _pair_failures[pair_key] if ts > (now - pair_window)
                ]
                failures = len(_pair_failures[pair_key])
                if failures >= pair_threshold:
                    cooldown = _get_pair_cooldown_seconds(failures)
                    last_failure = _pair_failures[pair_key][-1]
                    elapsed = now - last_failure
                    if elapsed < cooldown:
                        remaining_secs = int(cooldown - elapsed)
                        retry_after = max(1, int(math.ceil(cooldown - elapsed)))
                        if remaining_secs >= 60:
                            mins = max(1, remaining_secs // 60)
                            msg = (
                                "Too many failed login attempts for this account from your IP. "
                                f"Cooldown active for {mins} minute(s)."
                            )
                        else:
                            msg = (
                                "Too many failed login attempts for this account from your IP. "
                                f"Cooldown active for {remaining_secs} second(s)."
                            )
                        raise HTTPException(
                            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail=msg,
                            headers={"Retry-After": str(retry_after)},
                        )

    def _apply_progressive_delay(self, client_ip: str, email: str) -> None:
        """
        ADR-01 Progressive delay architecture (sleeps strictly outside _auth_rate_lock):
        - 1-3 failures: Immediate response (0s delay)
        - 4 failures (prior=3): step 1 delay
        - 5 failures (prior=4): step 2 delay
        """
        pair_key = (client_ip, email)
        with _auth_rate_lock:
            prior_failures = len(_pair_failures.get(pair_key, []))
        delay_seconds = 0.0
        if prior_failures == 3:
            delay_seconds = float(settings.LOGIN_RATE_LIMIT_DELAY_SECONDS)
        elif prior_failures == 4:
            delay_seconds = float(settings.LOGIN_RATE_LIMIT_STEP2_DELAY_SECONDS)
        if delay_seconds > 0:
            time.sleep(delay_seconds)

    def _record_failure(self, client_ip: str, email: str) -> None:
        """Records a failed login timestamp for the (IP, email) pair and IP."""
        now = time.time()
        pair_key = (client_ip, email)
        with _auth_rate_lock:
            self._bound_memory_locked(now)
            if pair_key not in _pair_failures:
                _pair_failures[pair_key] = []
            _pair_failures[pair_key].append(now)

            if client_ip not in _ip_failures:
                _ip_failures[client_ip] = []
            _ip_failures[client_ip].append(now)

    def _clear_success(self, client_ip: str, email: str) -> None:
        """Clears (IP, email) failure history upon successful authentication."""
        pair_key = (client_ip, email)
        with _auth_rate_lock:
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

        # 0. Pre-check thread-safe total IP rate limit across all attempts (valid + invalid)
        # prior to DB queries or expensive Argon2id verification, with zero blocking sleep.
        enforce_login_ip_rate_limit(client_ip)

        # 1. Pre-check bounded (IP, email)-pair cooldown and failed-attempt IP sliding window limits
        self._check_rate_limit(client_ip, clean_email)

        # 2. Apply progressive delay for 4th and 5th failed attempts
        self._apply_progressive_delay(client_ip, clean_email)

        if not _has_table(db, "users") or not _has_table(db, "refresh_tokens"):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication schema (migration 004+) is not initialized on this database.",
            )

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

    def authenticate_dev_user(
        self,
        db: Session,
        email: str,
        password: str,
    ) -> User:
        """
        Development-only authentication pathway active strictly when ENVIRONMENT='development'
        and ENABLE_DEV_LOGIN is not disabled.

        - Never enabled in staging, production, or test environments.
        - Never promotes to COLLEGE_ADMIN or FACULTY; binds strictly to STUDENT_ORGANIZER
          inside the dedicated 'ecoplan-dev-sandbox' institution.
        - Never bypasses authentication for existing provisioned institutional accounts.
        """
        from backend.app.core.security_config import is_dev_login_enabled
        from backend.app.models.institution import Institution
        from backend.app.models.membership import InstitutionMembership

        if not is_dev_login_enabled():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Development login is disabled outside development environment.",
            )

        if not password or not str(password).strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Password must not be empty.",
            )

        for required_tbl in ("users", "refresh_tokens", "institutions", "institution_memberships"):
            if not _has_table(db, required_tbl):
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Authentication and governance schema (migration 005+) is not initialized on this database.",
                )

        clean_email = email.lower().strip()

        sandbox_inst = (
            db.query(Institution)
            .filter(Institution.slug == "ecoplan-dev-sandbox")
            .first()
        )
        if not sandbox_inst:
            sandbox_inst = Institution(
                name="EcoPlan Development Sandbox",
                slug="ecoplan-dev-sandbox",
                domain="dev.ecoplan.local",
                is_active=True,
            )
            db.add(sandbox_inst)
            db.flush()
        elif not sandbox_inst.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Development sandbox institution is inactive.",
            )

        existing_user = (
            db.query(User).filter(func.lower(User.email) == clean_email).first()
        )
        if existing_user:
            if not existing_user.is_active:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Account is deactivated. Please contact your administrator.",
                )
            memberships = (
                db.query(InstitutionMembership)
                .filter(InstitutionMembership.user_id == existing_user.id)
                .all()
            )
            # Protect all provisioned accounts (real colleges, admins, faculty, or non-sandbox users)
            is_strict_sandbox_organizer = (
                len(memberships) == 1
                and memberships[0].institution_id == sandbox_inst.id
                and memberships[0].role == "STUDENT_ORGANIZER"
            )
            if not is_strict_sandbox_organizer:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid email or password",
                )
            if memberships[0].status != "ACTIVE":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Institution membership is {memberships[0].status.lower()}.",
                )
            db.commit()
            return existing_user

        # Provision safe temporary development organizer in sandbox institution
        local_part = clean_email.split("@", 1)[0].replace(".", " ").replace("_", " ").strip()
        display_name = (local_part[:80].title() if local_part else "Dev Tester") + " (Dev)"

        try:
            dev_user = User(
                email=clean_email,
                full_name=display_name,
                hashed_password=hash_password(secrets.token_urlsafe(32)),
                is_active=True,
                is_verified=True,
                failed_login_attempts=0,
            )
            db.add(dev_user)
            db.flush()

            dev_membership = InstitutionMembership(
                user_id=dev_user.id,
                institution_id=sandbox_inst.id,
                role="STUDENT_ORGANIZER",
                status="ACTIVE",
                department="Development Sandbox",
                membership_version=1,
            )
            db.add(dev_membership)
            db.commit()
            db.refresh(dev_user)
            return dev_user
        except SQLAlchemyError:
            db.rollback()
            raise

    def resolve_membership_claims(self, db: Session, user: User) -> Dict[str, Any]:
        """
        Authoritatively resolves active institution membership claims for access token generation.

        Rules:
        - If user holds 0 active memberships: returns {"email": user.email}.
        - If user holds 1 active membership: returns {"email": user.email, "membership_id": m.id, "role": m.role, "mv": m.membership_version}.
        - If user holds >1 active memberships: raises HTTP 400 Bad Request requiring explicit institution context.
        """
        from backend.app.models.membership import InstitutionMembership

        if not _has_table(db, "institution_memberships"):
            return {"email": user.email}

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
        if not _has_table(db, "refresh_tokens") or not _has_table(db, "users"):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication schema (migration 004+) is not initialized on this database.",
            )

        incoming_hash = hash_refresh_token(refresh_token_secret)
        bind = db.get_bind()
        is_postgresql = bind is not None and bind.dialect.name.lower() == "postgresql"

        query = db.query(RefreshToken).filter(RefreshToken.token_hash == incoming_hash)
        if is_postgresql:
            # Serialize concurrent refresh attempts on the exact token row so simultaneous
            # requests converge deterministically into the AES-GCM replacement grace window
            # rather than racing to mint duplicate child tokens.
            query = query.with_for_update()

        token_record = query.first()

        if not token_record:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or unrecognized refresh token",
            )

        now = datetime.now(timezone.utc)

        # 1. Check if token family was already revoked
        if token_record.is_revoked:
            self._revoke_family(db, token_record.family_id, commit=True)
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
                            db.rollback()
                            raise HTTPException(
                                status_code=status.HTTP_401_UNAUTHORIZED,
                                detail="User account is inactive or not found",
                            )
                        try:
                            claims = self.resolve_membership_claims(db, user)
                        except HTTPException:
                            db.rollback()
                            raise
                        access_token = create_access_token(
                            subject=user.id,
                            claims=claims,
                        )
                        expires_in = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
                        db.rollback()
                        return access_token, replacement_secret, expires_in

            # Outside grace window: REPLAY ATTACK! Revoke entire token family
            self._revoke_family(db, token_record.family_id, commit=True)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token replay detected. All active sessions in this family have been terminated.",
            )

        # 4. First-time consumption: verify user and claims BEFORE mutating token_record
        user = db.query(User).filter(User.id == token_record.user_id).first()
        if not user or not user.is_active:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User account is inactive or not found",
            )

        try:
            claims = self.resolve_membership_claims(db, user)
        except HTTPException:
            db.rollback()
            raise

        # Generate replacement secret and transition consumed state atomically
        new_secret = generate_refresh_token_secret()
        new_hash = hash_refresh_token(new_secret)

        token_record.is_consumed = True
        token_record.rotated_at = now
        token_record.grace_expires_at = now + timedelta(seconds=10)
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

        access_token = create_access_token(
            subject=user.id,
            claims=claims,
        )
        try:
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            raise

        expires_in = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
        return access_token, new_secret, expires_in

    def _revoke_family(self, db: Session, family_id: str, commit: bool = True) -> None:
        """Revokes all tokens associated with a given family ID."""
        db.query(RefreshToken).filter(RefreshToken.family_id == family_id).update(
            {"is_revoked": True}
        )
        if commit:
            db.commit()
        else:
            db.flush()

    def revoke_session(self, db: Session, refresh_token_secret: str) -> None:
        """Revokes the token family associated with the given refresh token secret (Logout)."""
        if not _has_table(db, "refresh_tokens"):
            return

        incoming_hash = hash_refresh_token(refresh_token_secret)
        token_record = (
            db.query(RefreshToken)
            .filter(RefreshToken.token_hash == incoming_hash)
            .first()
        )
        if token_record:
            self._revoke_family(db, token_record.family_id, commit=True)

    def revoke_user_sessions(
        self,
        db: Session,
        user_id: int,
        commit: bool = False,
    ) -> None:
        """
        Revokes all active refresh token families for a user (e.g. on role change or suspension).
        Defaults to flushing within the caller's transaction so membership mutations,
        session revocations, and MembershipAuditLog entries commit atomically together.
        """
        db.query(RefreshToken).filter(RefreshToken.user_id == user_id).update(
            {"is_revoked": True}
        )
        if commit:
            db.commit()
        else:
            db.flush()

    @staticmethod
    def _refresh_cookie_attributes() -> Dict[str, Any]:
        """Shared cookie attributes ensuring consistent flags across login, refresh, and logout."""
        return {
            "key": settings.REFRESH_COOKIE_NAME,
            "path": settings.REFRESH_COOKIE_PATH,
            "httponly": True,
            "samesite": settings.REFRESH_COOKIE_SAMESITE,
            "secure": settings.REFRESH_COOKIE_SECURE,
        }

    @staticmethod
    def set_refresh_cookie(response: Response, refresh_secret: str) -> None:
        """Configures the HttpOnly refresh token cookie on outgoing HTTP response."""
        attrs = AuthService._refresh_cookie_attributes()
        response.set_cookie(
            **attrs,
            value=refresh_secret,
            max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        )

    @staticmethod
    def delete_refresh_cookie(response: Response) -> None:
        """Clears the HttpOnly refresh token cookie on logout with matching cookie attributes."""
        attrs = AuthService._refresh_cookie_attributes()
        response.delete_cookie(**attrs)


auth_service = AuthService()

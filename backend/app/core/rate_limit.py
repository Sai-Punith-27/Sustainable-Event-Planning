"""
Endpoint-specific sliding-window rate limiting with pluggable store abstraction.

Initial deployment follows Decision C1 (single-worker FastAPI + reverse-proxy
ingress rate limiting) using bounded in-memory sliding windows protected by a
threading lock. The `RateLimitStore` interface isolates backend storage so a
centralized Redis implementation can drop in cleanly when scaling multi-worker.
"""

from abc import ABC, abstractmethod
import math
import threading
import time
from typing import Dict, List, Tuple

from fastapi import Depends, HTTPException, Request, status

from backend.app.core.config import settings
from backend.app.core.network import get_client_ip

_MAX_TRACKED_KEYS = 10000


class RateLimitStore(ABC):
    """Abstract sliding-window rate-limit store interface."""

    @abstractmethod
    def consume(self, key: str, limit: int, window_seconds: float) -> Tuple[bool, int]:
        """
        Records a hit for `key` if strictly under `limit` within `window_seconds`.
        Returns `(allowed, retry_after_seconds)`.
        """

    @abstractmethod
    def clear(self) -> None:
        """Clears stored counters (for isolated test fixtures)."""


class InMemorySlidingWindowStore(RateLimitStore):
    """Thread-safe bounded in-memory sliding window store for single-worker deployment."""

    def __init__(self, max_entries: int = _MAX_TRACKED_KEYS) -> None:
        self._lock = threading.Lock()
        self._buckets: Dict[str, List[float]] = {}
        self._max_entries = max_entries

    def _prune_locked(self, now: float, key: str, window_seconds: float) -> None:
        cutoff = now - window_seconds
        if key in self._buckets:
            self._buckets[key] = [ts for ts in self._buckets[key] if ts > cutoff]
            if not self._buckets[key]:
                del self._buckets[key]

        # Evict oldest entries cleanly if high-cardinality traffic hits ceiling
        if len(self._buckets) >= self._max_entries and key not in self._buckets:
            # Prune expired timestamps conservatively across buckets first
            expired_keys = [
                k for k, vals in self._buckets.items() if not vals or vals[-1] <= cutoff
            ]
            for k in expired_keys:
                del self._buckets[k]
            while len(self._buckets) >= self._max_entries:
                self._buckets.pop(next(iter(self._buckets)))

    def consume(self, key: str, limit: int, window_seconds: float) -> Tuple[bool, int]:
        if limit <= 0 or window_seconds <= 0:
            return True, 0
        now = time.monotonic()
        with self._lock:
            self._prune_locked(now, key, window_seconds)
            entries = self._buckets.get(key, [])
            if len(entries) >= limit:
                oldest = entries[0]
                retry_after = max(1, int(math.ceil(window_seconds - (now - oldest))))
                return False, retry_after
            entries.append(now)
            self._buckets[key] = entries
            return True, 0

    def clear(self) -> None:
        with self._lock:
            self._buckets.clear()


rate_limit_store: RateLimitStore = InMemorySlidingWindowStore()


def enforce_rate_limit(
    bucket: str,
    identifier: str,
    limit: int,
    window_seconds: int,
    detail: str,
) -> None:
    """Evaluates rate limit against the active store and raises 429 with Retry-After."""
    if not getattr(settings, "RATE_LIMIT_ENABLED", True):
        return
    allowed, retry_after = rate_limit_store.consume(
        key=f"{bucket}:{identifier}",
        limit=limit,
        window_seconds=float(window_seconds),
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=detail,
            headers={"Retry-After": str(retry_after)},
        )


def rate_limit_bootstrap(request: Request) -> None:
    enforce_rate_limit(
        bucket="bootstrap",
        identifier=get_client_ip(request),
        limit=settings.BOOTSTRAP_RATE_LIMIT_MAX,
        window_seconds=settings.BOOTSTRAP_RATE_LIMIT_WINDOW_SECONDS,
        detail="Too many bootstrap requests from this client. Please retry later.",
    )


def rate_limit_invitation_verify(request: Request) -> None:
    enforce_rate_limit(
        bucket="invitation_verify",
        identifier=get_client_ip(request),
        limit=settings.INVITATION_VERIFY_RATE_LIMIT_MAX,
        window_seconds=settings.INVITATION_VERIFY_RATE_LIMIT_WINDOW_SECONDS,
        detail="Too many invitation verification attempts. Please wait before retrying.",
    )


def rate_limit_invitation_accept(request: Request) -> None:
    enforce_rate_limit(
        bucket="invitation_accept",
        identifier=get_client_ip(request),
        limit=settings.INVITATION_ACCEPT_RATE_LIMIT_MAX,
        window_seconds=settings.INVITATION_ACCEPT_RATE_LIMIT_WINDOW_SECONDS,
        detail="Too many invitation acceptance attempts. Please wait before retrying.",
    )


def rate_limit_refresh(request: Request) -> None:
    enforce_rate_limit(
        bucket="auth_refresh",
        identifier=get_client_ip(request),
        limit=settings.REFRESH_RATE_LIMIT_MAX,
        window_seconds=settings.REFRESH_RATE_LIMIT_WINDOW_SECONDS,
        detail="Too many session refresh requests. Please wait before retrying.",
    )


def rate_limit_dev_login(request: Request) -> None:
    enforce_rate_limit(
        bucket="dev_login",
        identifier=get_client_ip(request),
        limit=settings.DEV_LOGIN_RATE_LIMIT_MAX,
        window_seconds=settings.DEV_LOGIN_RATE_LIMIT_WINDOW_SECONDS,
        detail="Too many development login attempts. Please wait before retrying.",
    )


def enforce_login_ip_rate_limit(client_ip: str) -> None:
    """
    Thread-safe per-IP sliding-window limit across all login attempts (valid and invalid),
    enforced before Argon2id verification without blocking sleeps.
    """
    enforce_rate_limit(
        bucket="auth_login_ip",
        identifier=client_ip,
        limit=settings.LOGIN_IP_RATE_LIMIT_MAX,
        window_seconds=settings.LOGIN_IP_RATE_LIMIT_WINDOW_SECONDS,
        detail="Too many login attempts from this IP address. Please wait before retrying.",
    )


def enforce_planning_rate_limit(request: Request, user_id: int) -> None:
    """
    Rate-limits expensive optimization, food/waste planning, and recommendation endpoints
    keyed by authenticated user ID (preventing cross-user campus NAT lockouts).
    """
    client_ip = get_client_ip(request)
    enforce_rate_limit(
        bucket="planning_compute",
        identifier=f"user:{user_id}" if user_id else f"ip:{client_ip}",
        limit=settings.PLANNING_RATE_LIMIT_MAX,
        window_seconds=settings.PLANNING_RATE_LIMIT_WINDOW_SECONDS,
        detail="Too many planning computation requests. Please wait briefly before retrying.",
    )

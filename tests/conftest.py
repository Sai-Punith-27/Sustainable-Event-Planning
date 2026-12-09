"""
Pytest configuration and fixtures.

NOTE ON DATABASE CONFIGURATION FOR TESTS:
- The production application (backend.app.core.database) is strictly configured for PostgreSQL.
- For isolated, zero-cost, and offline unit/integration test execution without requiring
  a running external PostgreSQL service, tests utilize an isolated in-memory SQLite
  database (via StaticPool) to instantiate the SQLAlchemy tables, populate test fixtures,
  and override the FastAPI `get_db` dependency.
- If an external PostgreSQL test database is available, set `TEST_DATABASE_URL` to point
  to it (e.g., postgresql://postgres:postgres@localhost:5432/test_events).
"""

import os
import pytest
from typing import Generator
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool

from backend.app.main import app
from backend.app.core.database import Base, get_db
from backend.app.core.security import create_access_token
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User

# Use TEST_DATABASE_URL if provided, otherwise in-memory SQLite for test isolation
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:")

connect_args = {"check_same_thread": False} if TEST_DATABASE_URL.startswith("sqlite") else {}
poolclass = StaticPool if TEST_DATABASE_URL.startswith("sqlite") else None

test_engine_kwargs = {"pool_pre_ping": True}
if poolclass:
    test_engine_kwargs["poolclass"] = poolclass
if connect_args:
    test_engine_kwargs["connect_args"] = connect_args

test_engine = create_engine(TEST_DATABASE_URL, **test_engine_kwargs)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


@pytest.fixture(autouse=True)
def _reset_rate_limiters_per_test():
    """Ensures isolated tests never accumulate sliding-window counters across cases."""
    from backend.app.core.rate_limit import rate_limit_store
    from backend.app.services.auth_service import _ip_failures, _pair_failures

    rate_limit_store.clear()
    _ip_failures.clear()
    _pair_failures.clear()
    yield
    rate_limit_store.clear()
    _ip_failures.clear()
    _pair_failures.clear()


@pytest.fixture(scope="session", autouse=True)
def setup_test_db():
    """Creates all database tables in the test database schema for SQLite in-memory isolation."""
    if TEST_DATABASE_URL.startswith("sqlite"):
        Base.metadata.create_all(bind=test_engine)
        yield
        Base.metadata.drop_all(bind=test_engine)
    else:
        yield


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    """Yields a database session with transaction rollback per test."""
    connection = test_engine.connect()
    transaction = connection.begin()
    session = TestingSessionLocal(bind=connection)

    yield session

    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture
def client(db_session: Session) -> Generator[TestClient, None, None]:
    """FastAPI TestClient with overridden get_db dependency (unauthenticated)."""
    def _override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def auth_headers(db_session: Session) -> dict:
    """
    Provisions an active test institution, user, and STUDENT_ORGANIZER membership
    in db_session and returns Bearer authorization headers.
    """
    inst = Institution(
        name="Test Integration College",
        slug="test-integration-college",
        domain="test-integration.edu",
        is_active=True,
    )
    db_session.add(inst)
    db_session.flush()

    user = User(
        email="organizer@test-integration.edu",
        full_name="Test Integration Organizer",
        hashed_password="hashed-test-password",
        is_active=True,
        is_verified=True,
    )
    db_session.add(user)
    db_session.flush()

    membership = InstitutionMembership(
        user_id=user.id,
        institution_id=inst.id,
        role="STUDENT_ORGANIZER",
        status="ACTIVE",
        membership_version=1,
    )
    db_session.add(membership)
    db_session.flush()

    token = create_access_token(
        subject=user.id,
        claims={
            "institution_id": inst.id,
            "membership_id": membership.id,
            "mv": membership.membership_version,
            "role": membership.role,
        },
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def auth_client(db_session: Session, auth_headers: dict) -> Generator[TestClient, None, None]:
    """Authenticated FastAPI TestClient bound to an active organizer membership."""
    def _override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        test_client.headers.update(auth_headers)
        yield test_client
    app.dependency_overrides.clear()

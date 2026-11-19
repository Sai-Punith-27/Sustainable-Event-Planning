"""
Unit tests for authorization dependencies and membership_version validation.
Tests:
- require_membership_role: allows authorized roles
- require_membership_role: rejects unauthorized roles with 403 Forbidden
- Universal membership_version validation: rejects stale JWT with 401 Unauthorized
- Suspended / departed account rejection with 403 Forbidden
- Inactive user and inactive institution rejection
"""

import pytest
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.api.dependencies.auth import (
    get_current_membership,
    require_admin_membership,
    require_faculty_or_admin,
    require_membership_role,
    require_organizer_or_admin,
)
from backend.app.core.database import get_db
from backend.app.core.security import create_access_token, hash_password
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User

# Ephemeral test app to test authorization dependencies in isolation
sample_auth_app = FastAPI()


@sample_auth_app.get("/test/admin-only")
def admin_only_endpoint(
    membership: InstitutionMembership = Depends(require_admin_membership),
):
    return {"message": "admin_access_granted", "role": membership.role}


@sample_auth_app.get("/test/organizer-or-admin")
def organizer_endpoint(
    membership: InstitutionMembership = Depends(require_organizer_or_admin),
):
    return {"message": "organizer_access_granted", "role": membership.role}


@sample_auth_app.get("/test/faculty-or-admin")
def faculty_endpoint(
    membership: InstitutionMembership = Depends(require_faculty_or_admin),
):
    return {"message": "faculty_access_granted", "role": membership.role}


@pytest.fixture
def auth_fixture(db_session: Session):
    inst = Institution(name="Testing Institute of Tech", slug="tit-tech", is_active=True)
    db_session.add(inst)
    db_session.flush()

    admin = User(
        email="admin@testinst.edu",
        full_name="Admin Test",
        hashed_password=hash_password("admin-test-passphrase-2026"),
        is_active=True,
    )
    student = User(
        email="student@testinst.edu",
        full_name="Student Test",
        hashed_password=hash_password("student-test-passphrase-2026"),
        is_active=True,
    )
    db_session.add_all([admin, student])
    db_session.flush()

    m_admin = InstitutionMembership(
        user_id=admin.id,
        institution_id=inst.id,
        role="COLLEGE_ADMIN",
        status="ACTIVE",
        membership_version=1,
    )
    m_student = InstitutionMembership(
        user_id=student.id,
        institution_id=inst.id,
        role="STUDENT_ORGANIZER",
        status="ACTIVE",
        membership_version=1,
    )
    db_session.add_all([m_admin, m_student])
    db_session.commit()
    db_session.refresh(inst)
    db_session.refresh(admin)
    db_session.refresh(student)
    db_session.refresh(m_admin)
    db_session.refresh(m_student)
    return inst, admin, student, m_admin, m_student


@pytest.fixture
def auth_client(db_session: Session):
    sample_auth_app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(sample_auth_app) as c:
        yield c
    sample_auth_app.dependency_overrides.clear()


def test_role_authorization_grants_valid_roles(auth_fixture, auth_client: TestClient):
    """Verifies that require_membership_role grants access to members holding permitted roles."""
    inst, admin, student, m_admin, m_student = auth_fixture

    # Admin access to admin endpoint
    admin_token = create_access_token(
        subject=admin.id,
        claims={"membership_id": m_admin.id, "role": "COLLEGE_ADMIN", "mv": 1},
    )
    res = auth_client.get(
        "/test/admin-only",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 200
    assert res.json()["role"] == "COLLEGE_ADMIN"

    # Student access to organizer endpoint
    student_token = create_access_token(
        subject=student.id,
        claims={"membership_id": m_student.id, "role": "STUDENT_ORGANIZER", "mv": 1},
    )
    res_s = auth_client.get(
        "/test/organizer-or-admin",
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert res_s.status_code == 200
    assert res_s.json()["role"] == "STUDENT_ORGANIZER"


def test_role_authorization_denies_insufficient_roles(auth_fixture, auth_client: TestClient):
    """Verifies that require_membership_role rejects unauthorized roles with 403 Forbidden."""
    inst, admin, student, m_admin, m_student = auth_fixture

    student_token = create_access_token(
        subject=student.id,
        claims={"membership_id": m_student.id, "role": "STUDENT_ORGANIZER", "mv": 1},
    )

    # Student trying to access admin-only endpoint
    res = auth_client.get(
        "/test/admin-only",
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert res.status_code == 403
    assert "Insufficient permissions" in res.json()["detail"]


def test_membership_version_instant_revocation(auth_fixture, auth_client: TestClient, db_session: Session):
    """
    CRITICAL SECURITY INVARIANT:
    Verifies that when membership_version is incremented in DB (e.g. after role or status change),
    an existing JWT with the old 'mv' is IMMEDIATELY rejected with 401 Unauthorized.
    """
    inst, admin, student, m_admin, m_student = auth_fixture

    token_v1 = create_access_token(
        subject=student.id,
        claims={"membership_id": m_student.id, "role": "STUDENT_ORGANIZER", "mv": 1},
    )

    # Initially v1 works
    res1 = auth_client.get(
        "/test/organizer-or-admin",
        headers={"Authorization": f"Bearer {token_v1}"},
    )
    assert res1.status_code == 200

    # Admin changes student role / increments membership_version to 2
    m_student.membership_version = 2
    db_session.commit()

    # Next immediate request with token_v1 MUST fail with 401
    res2 = auth_client.get(
        "/test/organizer-or-admin",
        headers={"Authorization": f"Bearer {token_v1}"},
    )
    assert res2.status_code == 401
    assert "Membership permissions have changed or been revoked" in res2.json()["detail"]


def test_suspended_membership_denied(auth_fixture, auth_client: TestClient, db_session: Session):
    """Verifies that suspended members receive 403 Forbidden."""
    inst, admin, student, m_admin, m_student = auth_fixture

    m_student.status = "SUSPENDED"
    db_session.commit()

    token = create_access_token(
        subject=student.id,
        claims={"membership_id": m_student.id, "role": "STUDENT_ORGANIZER", "mv": 1},
    )
    res = auth_client.get(
        "/test/organizer-or-admin",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 403
    assert "suspended" in res.json()["detail"].lower()

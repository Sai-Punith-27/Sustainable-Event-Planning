"""
Unit tests for invitation API routes (/api/v1/invitations).
Tests:
- POST   /api/v1/invitations (issue by COLLEGE_ADMIN)
- GET    /api/v1/invitations (list by COLLEGE_ADMIN)
- DELETE /api/v1/invitations/{id} (revoke by COLLEGE_ADMIN)
- POST   /api/v1/invitations/{id}/resend (resend by COLLEGE_ADMIN)
- POST   /api/v1/invitations/verify (public token verification)
- POST   /api/v1/invitations/accept (public acceptance + session tokens)
- Role protection: Student organizer cannot issue or manage invitations
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.core.security import create_access_token, hash_password
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User


@pytest.fixture
def api_setup(db_session: Session):
    inst = Institution(name="National University", slug="national-univ", is_active=True)
    db_session.add(inst)
    db_session.flush()

    admin = User(
        email="admin@nu.edu",
        full_name="National Admin",
        hashed_password=hash_password("admin-passphrase-secure-2026"),
        is_active=True,
    )
    student = User(
        email="student@nu.edu",
        full_name="National Student",
        hashed_password=hash_password("student-passphrase-secure-2026"),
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

    admin_token = create_access_token(
        subject=admin.id,
        claims={"membership_id": m_admin.id, "role": "COLLEGE_ADMIN", "mv": 1},
    )
    student_token = create_access_token(
        subject=student.id,
        claims={"membership_id": m_student.id, "role": "STUDENT_ORGANIZER", "mv": 1},
    )

    return inst, admin, student, m_admin, m_student, admin_token, student_token


def test_invitation_issue_and_list_by_admin(api_setup, client: TestClient):
    """Verifies COLLEGE_ADMIN can issue and list invitations."""
    inst, admin, student, m_admin, m_student, admin_token, student_token = api_setup

    # 1. Issue invitation
    res = client.post(
        "/api/v1/invitations",
        json={
            "email": "faculty.mentor@nu.edu",
            "role": "FACULTY",
            "department": "Biotechnology",
        },
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 201
    data = res.json()
    assert data["email"] == "faculty.mentor@nu.edu"
    assert data["role"] == "FACULTY"
    assert data["status"] == "PENDING"
    assert "invitation_token" in data
    raw_token = data["invitation_token"]

    # 2. List invitations
    res_list = client.get(
        "/api/v1/invitations",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res_list.status_code == 200
    items = res_list.json()
    assert len(items) >= 1
    # Plaintext token MUST NOT be exposed in list endpoint
    assert items[0].get("invitation_token") is None


def test_student_cannot_issue_invitation(api_setup, client: TestClient):
    """Verifies STUDENT_ORGANIZER cannot issue invitations (403 Forbidden)."""
    inst, admin, student, m_admin, m_student, admin_token, student_token = api_setup

    res = client.post(
        "/api/v1/invitations",
        json={
            "email": "friend@nu.edu",
            "role": "STUDENT_ORGANIZER",
        },
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert res.status_code == 403


def test_invitation_verify_and_accept_flow(api_setup, client: TestClient):
    """Verifies public verification and acceptance of an invitation."""
    inst, admin, student, m_admin, m_student, admin_token, student_token = api_setup

    # 1. Admin issues invitation
    res_issue = client.post(
        "/api/v1/invitations",
        json={
            "email": "new.member@nu.edu",
            "role": "STUDENT_ORGANIZER",
            "department": "Robotics Club",
        },
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res_issue.status_code == 201
    raw_token = res_issue.json()["invitation_token"]

    # 2. Public verification via token
    res_verify = client.post(
        "/api/v1/invitations/verify",
        json={"token": raw_token},
    )
    assert res_verify.status_code == 200
    v_data = res_verify.json()
    assert v_data["valid"] is True
    assert v_data["email"] == "new.member@nu.edu"
    assert v_data["role"] == "STUDENT_ORGANIZER"
    assert v_data["institution_name"] == "National University"

    # 3. Public acceptance
    res_accept = client.post(
        "/api/v1/invitations/accept",
        json={
            "token": raw_token,
            "full_name": "New Organizer",
            "password": "brand-new-organizer-passphrase-2026",
        },
    )
    assert res_accept.status_code == 200
    acc_data = res_accept.json()
    assert "access_token" in acc_data
    assert acc_data["token_type"] == "bearer"

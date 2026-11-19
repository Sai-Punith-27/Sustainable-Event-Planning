"""
Unit tests for membership and administration routes:
- /api/v1/memberships
- /api/v1/admin/audit-logs
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.core.security import create_access_token, hash_password
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User


@pytest.fixture
def membership_route_fixture(db_session: Session):
    inst = Institution(name="Apex University", slug="apex-univ", is_active=True)
    db_session.add(inst)
    db_session.flush()

    admin = User(
        email="admin@apex.edu",
        full_name="Apex Admin",
        hashed_password=hash_password("apex-admin-passphrase-2026"),
        is_active=True,
    )
    faculty = User(
        email="faculty@apex.edu",
        full_name="Dr. Apex",
        hashed_password=hash_password("apex-faculty-passphrase-2026"),
        is_active=True,
    )
    student = User(
        email="student@apex.edu",
        full_name="Student Apex",
        hashed_password=hash_password("apex-student-passphrase-2026"),
        is_active=True,
    )
    db_session.add_all([admin, faculty, student])
    db_session.flush()

    m_admin = InstitutionMembership(
        user_id=admin.id,
        institution_id=inst.id,
        role="COLLEGE_ADMIN",
        status="ACTIVE",
        membership_version=1,
    )
    m_faculty = InstitutionMembership(
        user_id=faculty.id,
        institution_id=inst.id,
        role="FACULTY",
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
    db_session.add_all([m_admin, m_faculty, m_student])
    db_session.commit()

    admin_token = create_access_token(
        subject=admin.id,
        claims={"membership_id": m_admin.id, "role": "COLLEGE_ADMIN", "mv": 1},
    )
    faculty_token = create_access_token(
        subject=faculty.id,
        claims={"membership_id": m_faculty.id, "role": "FACULTY", "mv": 1},
    )
    student_token = create_access_token(
        subject=student.id,
        claims={"membership_id": m_student.id, "role": "STUDENT_ORGANIZER", "mv": 1},
    )

    return inst, admin, faculty, student, m_admin, m_faculty, m_student, admin_token, faculty_token, student_token


def test_directory_access_permissions(membership_route_fixture, client: TestClient):
    """Verifies directory read access permissions: Admin & Faculty can view; Student denied."""
    *_, admin_token, faculty_token, student_token = membership_route_fixture

    # 1. Admin can access
    res_admin = client.get(
        "/api/v1/memberships",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res_admin.status_code == 200
    assert len(res_admin.json()) == 3

    # 2. Faculty can access
    res_faculty = client.get(
        "/api/v1/memberships",
        headers={"Authorization": f"Bearer {faculty_token}"},
    )
    assert res_faculty.status_code == 200
    assert len(res_faculty.json()) == 3

    # 3. Student is denied
    res_student = client.get(
        "/api/v1/memberships",
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert res_student.status_code == 403


def test_membership_status_update_permissions(membership_route_fixture, client: TestClient):
    """Verifies that only COLLEGE_ADMIN can update membership status."""
    inst, admin, faculty, student, m_admin, m_faculty, m_student, admin_token, faculty_token, student_token = membership_route_fixture

    # Student cannot suspend member
    res_s = client.put(
        f"/api/v1/memberships/{m_faculty.id}/status",
        json={"status": "SUSPENDED"},
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert res_s.status_code == 403

    # Faculty cannot suspend member
    res_f = client.put(
        f"/api/v1/memberships/{m_student.id}/status",
        json={"status": "SUSPENDED"},
        headers={"Authorization": f"Bearer {faculty_token}"},
    )
    assert res_f.status_code == 403

    # Admin can suspend member
    res_a = client.put(
        f"/api/v1/memberships/{m_student.id}/status",
        json={"status": "SUSPENDED"},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res_a.status_code == 200
    assert res_a.json()["status"] == "SUSPENDED"
    assert res_a.json()["membership_version"] == 2


def test_audit_logs_read_access(membership_route_fixture, client: TestClient):
    """Verifies that only COLLEGE_ADMIN can read audit logs."""
    *_, admin_token, faculty_token, student_token = membership_route_fixture

    # Student cannot read audit logs
    res_s = client.get(
        "/api/v1/admin/audit-logs",
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert res_s.status_code == 403

    # Faculty cannot read audit logs
    res_f = client.get(
        "/api/v1/admin/audit-logs",
        headers={"Authorization": f"Bearer {faculty_token}"},
    )
    assert res_f.status_code == 403

    # Admin can read audit logs
    res_a = client.get(
        "/api/v1/admin/audit-logs",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res_a.status_code == 200
    assert isinstance(res_a.json(), list)

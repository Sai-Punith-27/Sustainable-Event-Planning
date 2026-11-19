"""
Unit tests for initial college administrator provisioning and setup routes.
Tests:
- Atomic institution and admin user provisioning
- NIST password policy enforcement
- Duplicate provisioning refusal
- Status check endpoint
- Bootstrap endpoint authorization and permanent lockdown
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.core.config import settings
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User
from backend.app.services.provisioning_service import provisioning_service


def test_provisioning_service_success(db_session: Session):
    """Verifies successful atomic creation of institution, admin user, and membership."""
    inst, user, mem = provisioning_service.provision_initial_college_and_admin(
        db=db_session,
        institution_name="Indian Institute of Science",
        admin_email="admin@iisc.ac.in",
        admin_full_name="Prof. Sharma",
        admin_password="campus-solar-green-fest-2026",
        institution_slug="iisc-bangalore",
        admin_department="Office of the Dean",
    )

    assert inst.id is not None
    assert inst.name == "Indian Institute of Science"
    assert inst.slug == "iisc-bangalore"
    assert inst.is_active is True

    assert user.id is not None
    assert user.email == "admin@iisc.ac.in"
    assert user.full_name == "Prof. Sharma"
    assert user.is_active is True

    assert mem.id is not None
    assert mem.user_id == user.id
    assert mem.institution_id == inst.id
    assert mem.role == "COLLEGE_ADMIN"
    assert mem.status == "ACTIVE"
    assert mem.membership_version == 1


def test_provisioning_duplicate_refusal(db_session: Session):
    """Verifies that duplicate provisioning is strictly and permanently refused."""
    # First provisioning
    provisioning_service.provision_initial_college_and_admin(
        db=db_session,
        institution_name="First College",
        admin_email="admin1@college.edu",
        admin_full_name="First Admin",
        admin_password="secure-passphrase-alpha-2026",
    )

    # Second provisioning attempt must raise ValueError
    with pytest.raises(ValueError, match="already been completed"):
        provisioning_service.provision_initial_college_and_admin(
            db=db_session,
            institution_name="Second College",
            admin_email="admin2@college.edu",
            admin_full_name="Second Admin",
            admin_password="secure-passphrase-beta-2026",
        )


def test_provisioning_password_policy_enforcement(db_session: Session):
    """Verifies that short or compromised passwords are rejected during provisioning."""
    # Too short (<12 chars)
    with pytest.raises(ValueError, match="at least 12 characters"):
        provisioning_service.provision_initial_college_and_admin(
            db=db_session,
            institution_name="Tech University",
            admin_email="admin@tech.edu",
            admin_full_name="Tech Admin",
            admin_password="shortpwd",
        )

    # Common blocked password
    with pytest.raises(ValueError, match="too common"):
        provisioning_service.provision_initial_college_and_admin(
            db=db_session,
            institution_name="Tech University",
            admin_email="admin@tech.edu",
            admin_full_name="Tech Admin",
            admin_password="password12345",
        )


def test_setup_status_endpoint(client: TestClient, db_session: Session):
    """Verifies GET /api/v1/setup/status reports correct boolean status."""
    # Initially False
    res = client.get("/api/v1/setup/status")
    assert res.status_code == 200
    assert res.json() == {"is_provisioned": False}

    # Provision institution
    provisioning_service.provision_initial_college_and_admin(
        db=db_session,
        institution_name="National Institute of Technology",
        admin_email="admin@nit.edu",
        admin_full_name="NIT Admin",
        admin_password="green-campus-initiative-2026",
    )

    # Now True
    res2 = client.get("/api/v1/setup/status")
    assert res2.status_code == 200
    assert res2.json() == {"is_provisioned": True}


def test_bootstrap_endpoint_auth_and_lockdown(client: TestClient, db_session: Session):
    """Verifies POST /api/v1/setup/bootstrap requires secret and permanently locks."""
    payload = {
        "institution_name": "IIT Bombay",
        "institution_slug": "iit-bombay",
        "admin_email": "admin@iitb.ac.in",
        "admin_full_name": "Dean Admin",
        "admin_password": "mumbai-green-campus-2026",
    }

    # 1. Missing secret header -> 403 Forbidden
    res_no_secret = client.post("/api/v1/setup/bootstrap", json=payload)
    assert res_no_secret.status_code == 403

    # 2. Wrong secret header -> 403 Forbidden
    res_wrong_secret = client.post(
        "/api/v1/setup/bootstrap",
        json=payload,
        headers={"X-Bootstrap-Secret": "invalid-secret-key"},
    )
    assert res_wrong_secret.status_code == 403

    # 3. Correct secret header -> 201 Created
    res_success = client.post(
        "/api/v1/setup/bootstrap",
        json=payload,
        headers={"X-Bootstrap-Secret": settings.BOOTSTRAP_SECRET_KEY},
    )
    assert res_success.status_code == 201
    data = res_success.json()
    assert data["institution_name"] == "IIT Bombay"
    assert data["admin_email"] == "admin@iitb.ac.in"

    # 4. Repeat attempt with correct secret -> 400 Bad Request (Permanent Lockdown)
    res_repeat = client.post(
        "/api/v1/setup/bootstrap",
        json=payload,
        headers={"X-Bootstrap-Secret": settings.BOOTSTRAP_SECRET_KEY},
    )
    assert res_repeat.status_code == 400
    assert "already been completed" in res_repeat.json()["detail"]

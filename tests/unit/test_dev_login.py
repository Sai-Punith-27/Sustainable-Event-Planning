"""
Tests for development-only login mode (`GET /auth/dev-status`, `POST /auth/dev-login`)
and strict production/staging authentication isolation.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.core.config import settings
from backend.app.core.database import Base
from backend.app.core.security import decode_access_token, hash_password
from backend.app.core.security_config import is_dev_login_enabled
from backend.app.models.event import Event
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User


@pytest.mark.parametrize(
    "email",
    [
        "tester@gmail.com",
        "planner.user@outlook.com",
        "events_dev@yahoo.com",
        "organizer@customdomain.org",
        "student@college.edu",
    ],
)
def test_dev_login_allows_valid_emails_without_invitation_in_development(
    client, db_session, monkeypatch, email
):
    """
    When ENVIRONMENT=development, any valid email + non-empty password authenticates
    into a non-admin STUDENT_ORGANIZER development sandbox context.
    """
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "ENABLE_DEV_LOGIN", None)

    status_res = client.get("/api/v1/auth/dev-status")
    assert status_res.status_code == 200
    assert status_res.json()["development_login_enabled"] is True

    res = client.post(
        "/api/v1/auth/dev-login",
        json={"email": email, "password": "dev-pass-123"},
    )
    assert res.status_code == 200, res.text
    token = res.json()["access_token"]
    claims = decode_access_token(token)
    assert claims["email"] == email
    assert claims["role"] == "STUDENT_ORGANIZER"

    me_res = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_res.status_code == 200
    profile = me_res.json()
    assert profile["active_membership"]["role"] == "STUDENT_ORGANIZER"
    assert profile["active_membership"]["department"] == "Development Sandbox"
    sandbox = db_session.query(Institution).filter(Institution.slug == "ecoplan-dev-sandbox").one()
    assert profile["active_membership"]["institution_id"] == sandbox.id
    assert sandbox.name == "EcoPlan Development Sandbox"

    # Re-entering with same sandbox email preserves the same identity and works across refresh
    refresh_res = client.post(
        "/api/v1/auth/refresh",
        headers={"x-refresh-token": res.cookies[settings.REFRESH_COOKIE_NAME]},
    )
    assert refresh_res.status_code == 200


@pytest.mark.parametrize("bad_email", ["notanemail", "user@", "@gmail.com", "user name@gmail.com"])
def test_dev_login_rejects_invalid_email_formats(client, monkeypatch, bad_email):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    res = client.post(
        "/api/v1/auth/dev-login",
        json={"email": bad_email, "password": "valid_password"},
    )
    assert res.status_code == 422


@pytest.mark.parametrize("bad_password", ["", "   ", "\t\n"])
def test_dev_login_rejects_empty_or_whitespace_passwords(client, monkeypatch, bad_password):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    res = client.post(
        "/api/v1/auth/dev-login",
        json={"email": "tester@gmail.com", "password": bad_password},
    )
    assert res.status_code == 422


def test_dev_login_preserves_rbac_and_cross_institution_isolation(client, db_session, monkeypatch):
    """
    Dev login grants only STUDENT_ORGANIZER in EcoPlan Development Sandbox; it cannot
    perform admin governance, bypass ownership, or view other institutions' events.
    """
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "ENABLE_DEV_LOGIN", None)

    other_inst = Institution(name="Real College", slug="real-college-iso", is_active=True)
    db_session.add(other_inst)
    db_session.flush()
    other_admin = User(
        email="realadmin@college.edu",
        full_name="Real Admin",
        hashed_password=hash_password("RealAdminPassphrase!2026"),
        is_active=True,
    )
    db_session.add(other_admin)
    db_session.flush()
    db_session.add(
        InstitutionMembership(
            user_id=other_admin.id,
            institution_id=other_inst.id,
            role="COLLEGE_ADMIN",
            status="ACTIVE",
            membership_version=1,
        )
    )
    foreign_event = Event(
        name="Private College Event",
        event_type="SYMPOSIUM",
        expected_attendees=120,
        duration_days=1,
        institution_id=other_inst.id,
        original_creator_id=other_admin.id,
        owner_user_id=other_admin.id,
        is_legacy=False,
    )
    db_session.add(foreign_event)
    db_session.commit()

    # 1. Existing provisioned admin CANNOT be impersonated via /dev-login
    imp_res = client.post(
        "/api/v1/auth/dev-login",
        json={"email": "realadmin@college.edu", "password": "wrongpassword"},
    )
    assert imp_res.status_code == 401

    # 2. Dev user enters via Gmail into sandbox organizer role
    dev_res = client.post(
        "/api/v1/auth/dev-login",
        json={"email": "qa.tester@gmail.com", "password": "any-dev-password"},
    )
    assert dev_res.status_code == 200
    dev_hdrs = {"Authorization": f"Bearer {dev_res.json()['access_token']}"}

    # Cannot issue invitations or read admin audit logs (403)
    assert client.get("/api/v1/admin/audit-logs", headers=dev_hdrs).status_code == 403
    assert (
        client.post(
            "/api/v1/invitations",
            json={"email": "friend@gmail.com", "role": "STUDENT_ORGANIZER"},
            headers=dev_hdrs,
        ).status_code
        == 403
    )

    # Cross-institution event read returns 404 (not leaked)
    assert client.get(f"/api/v1/events/{foreign_event.id}", headers=dev_hdrs).status_code == 404

    # Can create and read own sandbox event cleanly
    own_ev = client.post(
        "/api/v1/events",
        json={
            "name": "Dev Sandbox Workshop",
            "event_type": "WORKSHOP",
            "expected_attendees": 50,
            "duration_days": 1,
        },
        headers=dev_hdrs,
    )
    assert own_ev.status_code == 201
    assert client.get(f"/api/v1/events/{own_ev.json()['id']}", headers=dev_hdrs).status_code == 200


@pytest.mark.parametrize("env_name", ["staging", "production", "test"])
def test_non_dev_environments_block_dev_login_and_reject_unregistered_or_bad_passwords(
    client, db_session, monkeypatch, env_name
):
    """
    Staging, production, and test must disable dev-login completely and enforce
    strict password validation on /auth/login.
    """
    monkeypatch.setattr(settings, "ENVIRONMENT", env_name)
    monkeypatch.setattr(settings, "ENABLE_DEV_LOGIN", None)

    assert is_dev_login_enabled() is False
    status_res = client.get("/api/v1/auth/dev-status")
    assert status_res.status_code == 200
    assert status_res.json()["development_login_enabled"] is False

    dev_attempt = client.post(
        "/api/v1/auth/dev-login",
        json={"email": "attacker@gmail.com", "password": "anything"},
    )
    assert dev_attempt.status_code == 403

    # Even if ENABLE_DEV_LOGIN is forcefully set True, runtime guard blocks outside development
    monkeypatch.setattr(settings, "ENABLE_DEV_LOGIN", True)
    assert is_dev_login_enabled() is False
    assert (
        client.post(
            "/api/v1/auth/dev-login",
            json={"email": "attacker@gmail.com", "password": "anything"},
        ).status_code
        == 403
    )

    # Standard /auth/login rejects unregistered users and wrong passwords
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "unregistered@gmail.com", "password": "any-password"},
        ).status_code
        == 401
    )

    real_user = User(
        email="real@outlook.com",
        full_name="Real Provisioned User",
        hashed_password=hash_password("CorrectPassword!2026"),
        is_active=True,
    )
    db_session.add(real_user)
    db_session.commit()

    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "real@outlook.com", "password": "WrongPassword"},
        ).status_code
        == 401
    )

"""
Initial administrator and institution provisioning service.
Provides safe, atomic, idempotent initialization of the initial college, its
first college administrator user, and the corresponding active membership.
"""

import json
import re
from typing import Optional, Tuple

from fastapi import HTTPException, status
from sqlalchemy import func, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from backend.app.core.error_sanitizer import sanitize_db_error
from backend.app.core.security import hash_password, validate_password_strength
from backend.app.models.audit import MembershipAuditLog
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User


class ProvisioningService:
    """Service governing initial college and administrator provisioning."""

    def is_provisioned(self, db: Session) -> bool:
        """Checks whether an institution has already been provisioned."""
        try:
            count = db.query(func.count(Institution.id)).scalar() or 0
            return count > 0
        except Exception:
            db.rollback()
            return False

    def provision_initial_college_and_admin(
        self,
        db: Session,
        institution_name: str,
        admin_email: str,
        admin_full_name: str,
        admin_password: str,
        institution_slug: Optional[str] = None,
        institution_domain: Optional[str] = None,
        admin_department: Optional[str] = None,
    ) -> Tuple[Institution, User, InstitutionMembership]:
        """
        Safely and atomically provisions the first institution, administrator user,
        and active COLLEGE_ADMIN membership.
        Refuses duplicate provisioning if any institution already exists.
        """
        clean_name = institution_name.strip()
        clean_email = admin_email.lower().strip()
        clean_full_name = admin_full_name.strip()

        if not clean_name:
            raise ValueError("Institution name cannot be empty.")
        if not clean_email or "@" not in clean_email:
            raise ValueError("A valid administrator email address is required.")
        if not clean_full_name:
            raise ValueError("Administrator full name cannot be empty.")

        # Validate password strength against NIST SP 800-63B
        is_valid_pwd, pwd_err = validate_password_strength(admin_password)
        if not is_valid_pwd:
            raise ValueError(pwd_err or "Invalid password")

        # Refuse duplicate provisioning: Check count under atomic transaction
        existing_institutions = db.query(func.count(Institution.id)).scalar() or 0
        if existing_institutions > 0:
            raise ValueError(
                "Initial college provisioning has already been completed. "
                "Duplicate provisioning is permanently refused."
            )

        # Generate slug if not provided
        slug = institution_slug
        if not slug:
            slug = re.sub(r"[^a-z0-9\-]", "", clean_name.lower().replace(" ", "-"))
        slug = slug.strip().strip("-")
        if not slug:
            slug = "college"

        # Check if slug exists
        if db.query(Institution).filter(Institution.slug == slug).first():
            raise ValueError(f"Institution slug '{slug}' is already taken.")

        # Check if user already exists
        user = db.query(User).filter(func.lower(User.email) == clean_email).first()
        if user:
            raise ValueError(
                f"User with email '{clean_email}' already exists. Cannot reuse for initial administrator."
            )

        try:
            # 1. Create User
            hashed_pwd = hash_password(admin_password)
            user = User(
                email=clean_email,
                full_name=clean_full_name,
                hashed_password=hashed_pwd,
                is_active=True,
                is_verified=True,
                failed_login_attempts=0,
            )
            db.add(user)
            db.flush()

            # 2. Create Institution
            institution = Institution(
                name=clean_name,
                slug=slug,
                domain=institution_domain.strip().lower() if institution_domain else None,
                is_active=True,
            )
            db.add(institution)
            db.flush()

            # 3. Create active Membership
            membership = InstitutionMembership(
                user_id=user.id,
                institution_id=institution.id,
                role="COLLEGE_ADMIN",
                status="ACTIVE",
                department=admin_department.strip() if admin_department else None,
                membership_version=1,
            )
            db.add(membership)
            db.flush()

            # 4. Append audit log
            audit_log = MembershipAuditLog(
                institution_id=institution.id,
                actor_user_id=user.id,
                target_user_id=user.id,
                target_email=user.email,
                action="INITIAL_ADMIN_PROVISIONED",
                details_json=json.dumps(
                    {
                        "institution_name": clean_name,
                        "institution_slug": slug,
                        "admin_email": clean_email,
                        "role": "COLLEGE_ADMIN",
                    }
                ),
            )
            db.add(audit_log)
            db.commit()
        except DBAPIError as e:
            db.rollback()
            raise sanitize_db_error(e, operation="initial institution provisioning") from e

        db.refresh(institution)
        db.refresh(user)
        db.refresh(membership)

        return institution, user, membership


provisioning_service = ProvisioningService()

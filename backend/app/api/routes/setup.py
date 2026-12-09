"""
Initial setup and bootstrap routes for Phase 4.1.2.
Implements:
- GET /setup/status: Check whether initial institution has been provisioned
- POST /setup/bootstrap: Guarded one-time HTTP bootstrap endpoint
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.api.dependencies.auth import validate_bootstrap_secret
from backend.app.core.database import get_db
from backend.app.core.error_sanitizer import safe_error_detail
from backend.app.core.rate_limit import rate_limit_bootstrap
from backend.app.schemas.setup import (
    BootstrapRequest,
    BootstrapResponse,
    BootstrapStatusResponse,
)
from backend.app.services.provisioning_service import provisioning_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/setup", tags=["Setup & Provisioning"])


@router.get(
    "/status",
    response_model=BootstrapStatusResponse,
    status_code=status.HTTP_200_OK,
    summary="Check Provisioning Status",
    description="Returns whether the initial institution has already been provisioned without revealing sensitive information.",
)
def get_setup_status(
    db: Session = Depends(get_db),
) -> BootstrapStatusResponse:
    """Returns is_provisioned: bool."""
    is_prov = provisioning_service.is_provisioned(db)
    return BootstrapStatusResponse(is_provisioned=is_prov)


@router.post(
    "/bootstrap",
    response_model=BootstrapResponse,
    status_code=status.HTTP_201_CREATED,
    summary="One-Time Bootstrap Provisioning",
    description="Guarded endpoint to provision the initial college and administrator. Requires X-Bootstrap-Secret header and permanently locks after first run.",
    dependencies=[Depends(rate_limit_bootstrap), Depends(validate_bootstrap_secret)],
)
def bootstrap_institution(
    payload: BootstrapRequest,
    db: Session = Depends(get_db),
) -> BootstrapResponse:
    """Atomically provisions the initial institution and administrator account."""
    if provisioning_service.is_provisioned(db):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Initial college provisioning has already been completed. Further bootstrap requests are refused.",
        )

    try:
        institution, user, membership = (
            provisioning_service.provision_initial_college_and_admin(
                db=db,
                institution_name=payload.institution_name,
                admin_email=payload.admin_email,
                admin_full_name=payload.admin_full_name,
                admin_password=payload.admin_password,
                institution_slug=payload.institution_slug,
                institution_domain=payload.institution_domain,
                admin_department=payload.admin_department,
            )
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=safe_error_detail(
                e,
                fallback="Unable to complete initial provisioning with the supplied details.",
                operation="bootstrap provisioning",
            ),
        )
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Database error during bootstrap provisioning")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to complete initial provisioning due to a temporary data access error.",
        )

    return BootstrapResponse(
        detail="Initial college and administrator successfully provisioned.",
        institution_id=institution.id,
        institution_name=institution.name,
        admin_user_id=user.id,
        admin_email=user.email,
    )

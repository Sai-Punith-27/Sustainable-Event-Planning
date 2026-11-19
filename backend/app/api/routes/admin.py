"""
College administration routes for Phase 4.1.2.
Implements:
- GET /admin/audit-logs: Read-only access to institution audit logs for COLLEGE_ADMIN
"""

from typing import List

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from backend.app.api.dependencies.auth import require_admin_membership
from backend.app.core.database import get_db
from backend.app.models.membership import InstitutionMembership
from backend.app.schemas.audit import AuditLogResponse
from backend.app.services.membership_service import membership_service

router = APIRouter(prefix="/admin", tags=["Administration"])


@router.get(
    "/audit-logs",
    response_model=List[AuditLogResponse],
    status_code=status.HTTP_200_OK,
    summary="Get Membership Audit Logs",
    description="Read-only access to the institution's immutable audit trail for college administrators.",
)
def get_audit_logs(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    admin_membership: InstitutionMembership = Depends(require_admin_membership),
    db: Session = Depends(get_db),
) -> List[AuditLogResponse]:
    """Retrieves institution audit logs."""
    logs = membership_service.get_audit_logs(
        db=db,
        institution_id=admin_membership.institution_id,
        limit=limit,
        offset=offset,
    )
    return [AuditLogResponse.model_validate(log) for log in logs]

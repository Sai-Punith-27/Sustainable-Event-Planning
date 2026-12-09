import logging
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.api.dependencies.auth import (
    get_current_membership,
    get_current_user_and_payload,
)
from backend.app.api.dependencies.event_auth import enforce_event_permission
from backend.app.core.database import get_db
from backend.app.core.error_sanitizer import safe_error_detail
from backend.app.models.assumption import Assumption
from backend.app.models.user import User
from backend.app.schemas.assumption import (
    AssumptionCreate,
    AssumptionUpdate,
    AssumptionResponse,
    ResolvedAssumption,
)
from backend.app.schemas.collaboration import CollaboratorPermission
from backend.app.services.assumption_service import assumption_service
from backend.app.services.event_service import event_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/assumptions", tags=["Assumptions"])


def _authorize_existing_assumption(
    assumption_id: int,
    permission: CollaboratorPermission,
    user_and_payload: Tuple[User, Dict[str, Any]],
    db: Session,
) -> Assumption:
    """
    Validates authentication/membership, loads an existing assumption record,
    and enforces either event-scoped permission (VIEW/EDIT) or global assumption
    role permission.
    """
    membership = get_current_membership(user_and_payload=user_and_payload, db=db)
    assumption = assumption_service.get_assumption(db=db, assumption_id=assumption_id)
    if not assumption:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Assumption with id {assumption_id} not found",
        )

    if assumption.event_id is not None:
        enforce_event_permission(
            event_id=assumption.event_id,
            permission=permission,
            user_and_payload=user_and_payload,
            db=db,
        )
    elif permission == CollaboratorPermission.EDIT:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Global default assumptions are read-only for institutional accounts and cannot be "
                "modified or deleted. Create an event-scoped assumption instead."
            ),
        )

    return assumption


@router.get(
    "/resolve",
    response_model=ResolvedAssumption,
    summary="Resolve an assumption parameter",
)
def resolve_assumption(
    parameter: str = Query(..., min_length=1, description="The parameter key to resolve"),
    event_id: Optional[int] = Query(default=None, description="Optional target event context"),
    category: Optional[str] = Query(default=None, description="Optional domain category filter"),
    allow_missing: bool = Query(
        default=False,
        description="If True, return 200 with is_resolved=False when missing, instead of 404",
    ),
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> ResolvedAssumption:
    """
    Resolves an assumption parameter with priority:
    1. Event-specific assumption
    2. Global reference assumption
    3. Missing
    """
    if event_id is not None:
        enforce_event_permission(
            event_id=event_id,
            permission=CollaboratorPermission.VIEW,
            user_and_payload=user_and_payload,
            db=db,
        )
    else:
        get_current_membership(user_and_payload=user_and_payload, db=db)

    resolved = assumption_service.resolve_assumption(
        db=db,
        parameter=parameter,
        event_id=event_id,
        category=category,
    )
    if not resolved.is_resolved and not allow_missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=resolved.explanation,
        )
    return resolved


@router.post(
    "",
    response_model=AssumptionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new assumption",
)
def create_assumption(
    assumption_in: AssumptionCreate,
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> AssumptionResponse:
    """
    Creates an assumption (global when event_id is null, or event-specific).
    Enforces event EDIT permission when event_id is provided, or active organizer/admin
    membership for global assumptions.
    """
    if assumption_in.event_id is not None:
        enforce_event_permission(
            event_id=assumption_in.event_id,
            permission=CollaboratorPermission.EDIT,
            user_and_payload=user_and_payload,
            db=db,
        )
    else:
        get_current_membership(user_and_payload=user_and_payload, db=db)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Global default assumptions are read-only for institutional accounts and cannot be "
                "created via this endpoint. Create an event-scoped assumption instead."
            ),
        )

    try:
        assumption = assumption_service.create_assumption(db=db, assumption_in=assumption_in)
        return assumption
    except KeyError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=safe_error_detail(
                e,
                fallback="Referenced assumption resource not found.",
                operation="creating assumption",
            ),
        )
    except ValueError as e:
        detail = safe_error_detail(
            e,
            fallback="Unable to create assumption with the supplied details.",
            operation="creating assumption",
        )
        status_code = (
            status.HTTP_404_NOT_FOUND
            if "does not exist" in detail.lower() or "not found" in detail.lower()
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=status_code, detail=detail)
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Database error creating assumption")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to create assumption due to a temporary data access error.",
        )


@router.get(
    "",
    response_model=List[AssumptionResponse],
    summary="List assumptions",
)
def list_assumptions(
    event_id: Optional[int] = Query(default=None, description="Filter by event_id"),
    category: Optional[str] = Query(default=None, description="Filter by domain category"),
    parameter: Optional[str] = Query(default=None, description="Filter by parameter key"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> List[AssumptionResponse]:
    """
    Retrieves paginated assumptions matching optional query filters, strictly
    scoped to global assumptions and events the caller is authorized to view.
    """
    membership = get_current_membership(user_and_payload=user_and_payload, db=db)
    if event_id is not None:
        enforce_event_permission(
            event_id=event_id,
            permission=CollaboratorPermission.VIEW,
            user_and_payload=user_and_payload,
            db=db,
        )
        return assumption_service.list_assumptions(
            db=db,
            event_id=event_id,
            category=category,
            parameter=parameter,
            skip=skip,
            limit=limit,
        )

    return assumption_service.list_assumptions_for_membership(
        db=db,
        membership=membership,
        category=category,
        parameter=parameter,
        skip=skip,
        limit=limit,
    )


@router.get(
    "/{assumption_id}",
    response_model=AssumptionResponse,
    summary="Retrieve an assumption by ID",
)
def get_assumption(
    assumption_id: int,
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> AssumptionResponse:
    """Retrieves a single assumption by its primary key ID after authorization checks."""
    return _authorize_existing_assumption(
        assumption_id=assumption_id,
        permission=CollaboratorPermission.VIEW,
        user_and_payload=user_and_payload,
        db=db,
    )


@router.put(
    "/{assumption_id}",
    response_model=AssumptionResponse,
    summary="Update an existing assumption",
)
@router.patch(
    "/{assumption_id}",
    response_model=AssumptionResponse,
    summary="Patch an existing assumption",
)
def update_assumption(
    assumption_id: int,
    update_data: AssumptionUpdate,
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> AssumptionResponse:
    """Updates fields of an existing assumption record after authorization checks."""
    _authorize_existing_assumption(
        assumption_id=assumption_id,
        permission=CollaboratorPermission.EDIT,
        user_and_payload=user_and_payload,
        db=db,
    )
    try:
        assumption = assumption_service.update_assumption(
            db=db,
            assumption_id=assumption_id,
            update_data=update_data,
        )
    except KeyError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=safe_error_detail(
                e,
                fallback=f"Assumption with id {assumption_id} not found",
                operation="updating assumption",
            ),
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=safe_error_detail(
                e,
                fallback="Unable to update assumption with the supplied values.",
                operation="updating assumption",
            ),
        )
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Database error updating assumption id=%s", assumption_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to update assumption due to a temporary data access error.",
        )
    if not assumption:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Assumption with id {assumption_id} not found",
        )
    return assumption


@router.delete(
    "/{assumption_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an assumption",
)
def delete_assumption(
    assumption_id: int,
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> None:
    """Deletes an assumption record after authorization checks."""
    _authorize_existing_assumption(
        assumption_id=assumption_id,
        permission=CollaboratorPermission.EDIT,
        user_and_payload=user_and_payload,
        db=db,
    )
    try:
        deleted = assumption_service.delete_assumption(db=db, assumption_id=assumption_id)
    except KeyError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=safe_error_detail(
                e,
                fallback=f"Assumption with id {assumption_id} not found",
                operation="deleting assumption",
            ),
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=safe_error_detail(
                e,
                fallback="Unable to delete assumption.",
                operation="deleting assumption",
            ),
        )
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Database error deleting assumption id=%s", assumption_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to delete assumption due to a temporary data access error.",
        )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Assumption with id {assumption_id} not found",
        )

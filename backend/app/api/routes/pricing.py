from datetime import date
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.schemas.pricing import (
    PriceResolutionRequest,
    PriceSourceType,
    PriceVerificationStatus,
    ReferencePriceCreate,
    ReferencePriceResponse,
    ReferencePriceUpdate,
    ResolvedPrice,
)
from backend.app.services.pricing_service import pricing_service

router = APIRouter(prefix="/pricing", tags=["Pricing"])


@router.get(
    "/resolve",
    response_model=ResolvedPrice,
    summary="Resolve authoritative price for an item or service",
)
def resolve_price(
    item_name: str = Query(..., min_length=1, description="Item or service name to resolve"),
    category: str = Query(..., min_length=1, description="Cost category"),
    location: Optional[str] = Query(default=None, description="Campus venue or location context"),
    target_date: Optional[date] = Query(default=None, description="Target date for price validity"),
    allow_unverified: bool = Query(default=False, description="Whether unverified prices can be matched"),
    allow_missing: bool = Query(
        default=False,
        description="If True, returns 200 with is_resolved=False when missing, rather than 404",
    ),
    db: Session = Depends(get_db),
) -> ResolvedPrice:
    """
    Resolves the authoritative price following the priority hierarchy:
    ACTUAL > USER_PROVIDED > ML_PREDICTED > ESTIMATED > REFERENCE.
    Enforces date validity and verification status filtering.
    """
    resolved = pricing_service.resolve_price(
        db=db,
        item_name=item_name,
        category=category,
        location=location,
        target_date=target_date,
        allow_unverified=allow_unverified,
    )
    if not resolved.is_resolved and not allow_missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=resolved.explanation,
        )
    return resolved


@router.post(
    "",
    response_model=ReferencePriceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new pricing catalog record",
)
def create_price(
    price_in: ReferencePriceCreate,
    db: Session = Depends(get_db),
) -> ReferencePriceResponse:
    """Creates a new pricing entry in the catalog."""
    return pricing_service.create_price(db=db, price_in=price_in)


@router.get(
    "",
    response_model=List[ReferencePriceResponse],
    summary="List pricing catalog records",
)
def list_prices(
    category: Optional[str] = Query(default=None, description="Filter by cost category"),
    location: Optional[str] = Query(default=None, description="Filter by location substring"),
    source_type: Optional[str] = Query(default=None, description="Filter by source type (ACTUAL, REFERENCE, etc.)"),
    verification_status: Optional[str] = Query(default=None, description="Filter by verification status"),
    is_active: Optional[bool] = Query(default=None, description="Filter by active status"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> List[ReferencePriceResponse]:
    """Retrieves paginated pricing records matching optional filters."""
    return pricing_service.list_prices(
        db=db,
        category=category,
        location=location,
        source_type=source_type,
        verification_status=verification_status,
        is_active=is_active,
        skip=skip,
        limit=limit,
    )


@router.get(
    "/{price_id}",
    response_model=ReferencePriceResponse,
    summary="Get pricing record by ID",
)
def get_price(
    price_id: int,
    db: Session = Depends(get_db),
) -> ReferencePriceResponse:
    """Retrieves a single pricing record by primary key."""
    record = pricing_service.get_price(db=db, price_id=price_id)
    if not record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Pricing record with id {price_id} not found.",
        )
    return record


@router.put(
    "/{price_id}",
    response_model=ReferencePriceResponse,
    summary="Update pricing record",
)
def update_price(
    price_id: int,
    price_in: ReferencePriceUpdate,
    db: Session = Depends(get_db),
) -> ReferencePriceResponse:
    """Updates an existing pricing record."""
    updated = pricing_service.update_price(db=db, price_id=price_id, price_in=price_in)
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Pricing record with id {price_id} not found.",
        )
    return updated


@router.delete(
    "/{price_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete pricing record",
)
def delete_price(
    price_id: int,
    db: Session = Depends(get_db),
) -> None:
    """Deletes a pricing record by ID."""
    deleted = pricing_service.delete_price(db=db, price_id=price_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Pricing record with id {price_id} not found.",
        )


@router.post(
    "/seed-defaults",
    summary="Seed standard baseline reference prices across all 13 categories",
)
def seed_defaults(
    db: Session = Depends(get_db),
) -> dict:
    """Seeds baseline catalog benchmark rates if empty."""
    count = pricing_service.seed_baseline_prices_if_empty(db=db)
    return {"message": f"Seeded or verified {count} baseline reference price records."}


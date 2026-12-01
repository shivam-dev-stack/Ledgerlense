import logging
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.reconciliation import (
    AllocationCreate,
    CandidateReviewRead,
    CandidateReviewRequest,
    ManualAllocationResponse,
    PaymentAllocationRead,
    ReconciliationCandidateRead,
    ReconciliationCandidatePage,
    ReconciliationRunPage,
    ReconciliationRunRead,
    ReconciliationRunRequest,
    TransactionAllocationStatusRead,
)
from app.services.reconciliation import (
    ReconciliationConflictError,
    ReconciliationNotFoundError,
    ReconciliationPersistenceError,
    create_manual_allocation,
    get_reconciliation_run,
    get_transaction_allocation_status,
    list_reconciliation_candidates,
    list_reconciliation_runs,
    review_candidate,
    run_reconciliation,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/reconciliation", tags=["reconciliation"])


@router.post(
    "/run",
    response_model=ReconciliationRunRead,
    status_code=status.HTTP_201_CREATED,
)
def run_reconciliation_endpoint(
    db: Annotated[Session, Depends(get_db)],
    request: ReconciliationRunRequest | None = None,
) -> ReconciliationRunRead:
    try:
        return ReconciliationRunRead.model_validate(
            run_reconciliation(
                db,
                date_window_days=(
                    request.date_window_days if request is not None else 30
                ),
            )
        )
    except ReconciliationPersistenceError as exc:
        logger.error("Reconciliation execution failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Reconciliation service unavailable",
        ) from exc


@router.get("/runs", response_model=ReconciliationRunPage)
def list_reconciliation_runs_endpoint(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ReconciliationRunPage:
    try:
        items, total = list_reconciliation_runs(db, limit=limit, offset=offset)
    except ReconciliationPersistenceError as exc:
        logger.error("Reconciliation run listing failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Reconciliation service unavailable",
        ) from exc
    return ReconciliationRunPage(items=items, total=total, limit=limit, offset=offset)


@router.get("/runs/{run_id}", response_model=ReconciliationRunRead)
def get_reconciliation_run_endpoint(
    run_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> ReconciliationRunRead:
    try:
        run = get_reconciliation_run(db, run_id)
    except ReconciliationPersistenceError as exc:
        logger.error("Reconciliation run lookup failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Reconciliation service unavailable",
        ) from exc
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reconciliation run not found",
        )
    return ReconciliationRunRead.model_validate(run)


@router.get("/candidates", response_model=ReconciliationCandidatePage)
def list_reconciliation_candidates_endpoint(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    run_id: UUID | None = None,
    candidate_status: Annotated[
        Literal["pending", "allocated", "rejected", "left_unmatched"] | None,
        Query(alias="status"),
    ] = None,
) -> ReconciliationCandidatePage:
    try:
        items, total = list_reconciliation_candidates(
            db,
            limit=limit,
            offset=offset,
            run_id=run_id,
            status=candidate_status,
        )
    except ReconciliationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ReconciliationPersistenceError as exc:
        logger.error("Reconciliation candidate listing failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Reconciliation service unavailable",
        ) from exc
    return ReconciliationCandidatePage(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/allocations",
    response_model=ManualAllocationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_manual_allocation_endpoint(
    request: AllocationCreate,
    db: Annotated[Session, Depends(get_db)],
) -> ManualAllocationResponse:
    try:
        allocation = create_manual_allocation(db, request)
    except ReconciliationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ReconciliationConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ReconciliationPersistenceError as exc:
        logger.error("Manual payment allocation failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Reconciliation service unavailable",
        ) from exc
    return ManualAllocationResponse(
        allocation=PaymentAllocationRead.model_validate(allocation)
    )


@router.post(
    "/candidates/{candidate_id}/review",
    response_model=CandidateReviewRead,
)
def review_candidate_endpoint(
    candidate_id: UUID,
    request: CandidateReviewRequest,
    db: Annotated[Session, Depends(get_db)],
) -> CandidateReviewRead:
    try:
        candidate, event, allocation = review_candidate(
            db,
            candidate_id=candidate_id,
            request=request,
        )
    except ReconciliationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ReconciliationConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ReconciliationPersistenceError as exc:
        logger.error("Candidate review failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Reconciliation service unavailable",
        ) from exc
    return CandidateReviewRead(
        candidate=ReconciliationCandidateRead.model_validate(candidate),
        event_id=event.id,
        action=event.action,
        allocation=(
            PaymentAllocationRead.model_validate(allocation)
            if allocation is not None
            else None
        ),
    )


@router.get(
    "/transactions/{transaction_id}/status",
    response_model=TransactionAllocationStatusRead,
)
def get_transaction_allocation_status_endpoint(
    transaction_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> TransactionAllocationStatusRead:
    try:
        result = get_transaction_allocation_status(db, transaction_id)
    except ReconciliationPersistenceError as exc:
        logger.error("Transaction allocation status lookup failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Reconciliation service unavailable",
        ) from exc
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Bank transaction not found",
        )
    return TransactionAllocationStatusRead(**result)

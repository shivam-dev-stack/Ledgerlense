from fastapi import APIRouter, Depends

from app.api.v1.anomalies import router as anomalies_router
from app.api.v1.audit import router as audit_router
from app.api.v1.auth import router as auth_router
from app.api.v1.documents import router as documents_router
from app.api.v1.health import router as health_router
from app.api.v1.investigations import router as investigations_router
from app.api.v1.invoices import router as invoices_router
from app.api.v1.reconciliation import router as reconciliation_router
from app.api.v1.settings import router as settings_router
from app.api.v1.transactions import router as transactions_router
from app.api.v1.vendors import router as vendors_router
from app.auth.clerk import get_current_user

api_router = APIRouter()
api_router.include_router(health_router)

protected_router = APIRouter(dependencies=[Depends(get_current_user)])
protected_router.include_router(auth_router)
protected_router.include_router(anomalies_router)
protected_router.include_router(audit_router)
protected_router.include_router(documents_router)
protected_router.include_router(invoices_router)
protected_router.include_router(investigations_router)
protected_router.include_router(reconciliation_router)
protected_router.include_router(settings_router)
protected_router.include_router(transactions_router)
protected_router.include_router(vendors_router)

api_router.include_router(protected_router)

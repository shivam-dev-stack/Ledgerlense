from fastapi import APIRouter

from app.api.v1.documents import router as documents_router
from app.api.v1.health import router as health_router
from app.api.v1.invoices import router as invoices_router
from app.api.v1.transactions import router as transactions_router
from app.api.v1.vendors import router as vendors_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(documents_router)
api_router.include_router(invoices_router)
api_router.include_router(transactions_router)
api_router.include_router(vendors_router)

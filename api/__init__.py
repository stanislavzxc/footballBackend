"""
API package initialization
"""
from fastapi import APIRouter

# Create a main API router
api_router = APIRouter()

# Import and include all API routers
from api.admin import admin_router
from api.payments import router as payments_router
from api.refunds import router as refunds_router
from api.chat import router as chat_router
from api.public import router as public_router

api_router.include_router(admin_router)
api_router.include_router(payments_router)
api_router.include_router(refunds_router)
api_router.include_router(chat_router)
api_router.include_router(public_router)
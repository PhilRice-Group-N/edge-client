"""Local contract v0.1.0 (accepted)."""

from fastapi import APIRouter

from edge.api.local.routes import router as routes_router

LOCAL_API_VERSION = "0.1.0"


def make_router() -> APIRouter:
    router = APIRouter(prefix="/local")
    router.include_router(routes_router)
    return router

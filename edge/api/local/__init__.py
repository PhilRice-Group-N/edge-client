"""Local contract v0.5.0 (proposed): v0.4.0 plus genuine replay source labels."""

from fastapi import APIRouter

from edge.api.local.routes import router as routes_router

LOCAL_API_VERSION = "0.5.0"
ACCEPTED_API_VERSION = "0.1.0"  # the last version with an owner decision


def make_router() -> APIRouter:
    router = APIRouter(prefix="/local")
    router.include_router(routes_router)
    return router

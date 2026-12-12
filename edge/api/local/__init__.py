"""Local contract v0.3.0 (proposed): accepted v0.1.0 plus ``GET /local/sync/status`` (#8) and
the device credential state (#12)."""

from fastapi import APIRouter

from edge.api.local.routes import router as routes_router

LOCAL_API_VERSION = "0.3.0"
ACCEPTED_API_VERSION = "0.1.0"  # the last version with an owner decision


def make_router() -> APIRouter:
    router = APIRouter(prefix="/local")
    router.include_router(routes_router)
    return router

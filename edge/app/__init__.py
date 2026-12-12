"""FastAPI application factory."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from edge.api.local import LOCAL_API_VERSION, make_router
from edge.api.local.errors import (
    LocalApiError,
    http_error_handler,
    local_error_handler,
    unexpected_error_handler,
    validation_error_handler,
)
from edge.api.local.fixtures import FIXTURE_MODELS, payload
from edge.app.static import static_fallback
from edge.hal.replay import DatasetReplayBackend
from edge.hal.simulated import SimulatedBackend
from edge.settings import Settings
from edge.storage import open_storage


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Opened at startup, not in the factory, so the OpenAPI snapshot tool touches no data.
        # Backend first: a bad replay manifest then fails before any engine exists to leak.
        app.state.backend = (
            DatasetReplayBackend(settings.replay_manifest)
            if settings.capture_backend == "replay"
            else SimulatedBackend()
        )
        app.state.engine, app.state.blobs = open_storage(settings.data_dir)
        try:
            yield
        finally:
            app.state.engine.dispose()

    app = FastAPI(
        lifespan=lifespan,
        title="GrainVision local edge API",
        version=LOCAL_API_VERSION,
        description=(
            "Accepted /local contract v0.1.0 (Project Owner decision with an owner exception "
            "for Shared Edge and kiosk-ui agreement). Sessions, pairs and training captures "
            "persist locally from a synthetic simulated or dataset-replay capture backend; "
            "device and settings operations return synthetic fixtures. There is no hardware "
            "capture, QC, inference or sync."
        ),
        docs_url=None,
        redoc_url=None,
        openapi_url="/local/openapi.json",
    )
    app.state.settings = settings
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    app.add_exception_handler(LocalApiError, local_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(HTTPException, http_error_handler)
    app.add_exception_handler(Exception, unexpected_error_handler)

    @app.middleware("http")
    async def fixture_header(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/local/") and request.url.path != "/local/health":
            response.headers["X-GrainVision-Fixture"] = "synthetic"
        return response

    app.include_router(make_router())
    app.router.default = static_fallback(settings.kiosk_dist_dir)
    original_openapi = app.openapi

    def contract_openapi():
        schema = original_openapi()
        schema["info"]["x-contract-status"] = "accepted"
        for path in schema["paths"].values():
            for operation in path.values():
                if "x-edge-services" not in operation:
                    continue
                operation_id = operation["operationId"]
                if operation_id in FIXTURE_MODELS:
                    success = next(
                        (value for key, value in operation["responses"].items() if int(key) < 300),
                        None,
                    )
                    if success is not None:
                        success["content"]["application/json"]["example"] = payload(operation_id)
                validation = operation.get("responses", {}).get("422")
                if validation and "HTTPValidationError" in str(validation):
                    operation["responses"]["422"] = {
                        "description": "invalid request",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/ErrorResponse"},
                                "example": {
                                    "error": {"code": "invalid", "message": "Invalid request"}
                                },
                            }
                        },
                    }
        return schema

    app.openapi = contract_openapi
    return app

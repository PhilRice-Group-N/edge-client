"""FastAPI application factory."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from edge import identity
from edge.api.local import ACCEPTED_API_VERSION, LOCAL_API_VERSION, make_router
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
from edge.qc import CoreCaptureQc
from edge.settings import Settings
from edge.storage import open_storage
from edge.sync.client import SyncClient
from edge.sync.worker import Backoff, OutboxWorker

REAL_DATA_PATHS = {"/local/health", "/local/sync/status"}
logger = logging.getLogger(__name__)


def load_credential(settings: Settings) -> identity.Credential | None:
    """The enrolled credential. A broken file is logged, not fatal: capture must keep working."""
    try:
        return identity.load(settings.data_dir)
    except (ValueError, PermissionError) as exc:
        logger.error("device credential unusable, sync stays off: %s", exc)
        return None


def make_worker(
    settings: Settings, engine, blobs, credential: identity.Credential | None
) -> OutboxWorker | None:
    """The outbox worker, or None without a sync URL or an enrolled device (entries stay queued)."""
    if settings.sync_url is None:
        return None
    if credential is None:
        logger.warning("sync URL set but the device is not enrolled: python -m edge.identity")
        return None
    client = SyncClient(
        settings.sync_url,
        device_id=credential.device_id,
        device_token=credential.token.get_secret_value(),
        timeout=settings.sync_timeout_seconds,
    )
    backoff = Backoff(settings.sync_backoff_base_seconds, settings.sync_backoff_cap_seconds)
    hybrid_model = (
        str(settings.hybrid_model_artifact_id) if settings.hybrid_model_artifact_id else None
    )
    return OutboxWorker(
        engine, blobs, client, backoff=backoff, hybrid_model_artifact_id=hybrid_model
    )


def open_backend(settings: Settings):
    if settings.capture_backend == "replay":
        return DatasetReplayBackend(settings.replay_manifest)
    if settings.capture_backend == "legacy_pi":
        from edge.hal.legacy_pi import Exposure, RelayLevels, open_legacy_pi  # Pi-only

        levels = None
        if settings.legacy_pi_illumination_armed:
            levels = RelayLevels(
                white=settings.legacy_pi_relay_white_level,
                nir=settings.legacy_pi_relay_nir_level,
                power_pin=settings.legacy_pi_power_pin,
                power_on=settings.legacy_pi_power_on_level,
            )
        exposures = {
            "white": Exposure(
                settings.legacy_pi_white_exposure_us,
                settings.legacy_pi_white_gain,
                ev=settings.legacy_pi_white_ev,
                lens_position=settings.legacy_pi_white_lens_position,
                auto_exposure=settings.legacy_pi_white_auto_exposure,
            ),
            "nir": Exposure(
                settings.legacy_pi_nir_exposure_us,
                settings.legacy_pi_nir_gain,
                ev=settings.legacy_pi_nir_ev,
                lens_position=settings.legacy_pi_nir_lens_position,
                auto_exposure=settings.legacy_pi_nir_auto_exposure,
            ),
        }
        return open_legacy_pi(
            settings.legacy_pi_camera,
            levels,
            exposures,
            settle_ms=settings.legacy_pi_settle_ms,
        )
    return SimulatedBackend()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Opened at startup, not in the factory, so the OpenAPI snapshot tool touches no data.
        # Backend first: a bad replay manifest then fails before any engine exists to leak.
        app.state.backend = open_backend(settings)
        app.state.engine, app.state.blobs = open_storage(settings.data_dir)
        credential = app.state.credential = load_credential(settings)
        worker = app.state.sync_worker = make_worker(
            settings, app.state.engine, app.state.blobs, credential
        )
        if worker is not None:
            worker.start()
        try:
            yield
        finally:
            if worker is not None:
                worker.stop()
                worker.client.close()
            app.state.engine.dispose()
            if hasattr(app.state.backend, "close"):
                app.state.backend.close()

    app = FastAPI(
        lifespan=lifespan,
        title="GrainVision local edge API",
        version=LOCAL_API_VERSION,
        description=(
            f"Proposed /local contract v{LOCAL_API_VERSION}: the accepted v{ACCEPTED_API_VERSION} "
            "(Project Owner decision with an owner exception for Shared Edge and kiosk-ui "
            "agreement) plus GET /local/sync/status (v0.2.0), the device credential state "
            "(v0.3.0) and a session's api-server sampleId, which captures need (v0.4.0). "
            "Sessions, pairs and training captures persist locally from a synthetic "
            "simulated or dataset-replay capture backend, after Capture QC through the pinned "
            "grainvision_core (failures are not stored). Registration reads the credential "
            "enrolled at the device console, which never crosses this API; regions and settings "
            "return synthetic fixtures. Submitted pairs are queued for sync, which the outbox "
            "worker uploads when a sync URL is configured and the device is enrolled. "
            "There is no hardware capture or inference."
        ),
        docs_url=None,
        redoc_url=None,
        openapi_url="/local/openapi.json",
    )
    app.state.settings = settings
    app.state.qc = CoreCaptureQc()
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    app.add_exception_handler(LocalApiError, local_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(HTTPException, http_error_handler)
    app.add_exception_handler(Exception, unexpected_error_handler)

    @app.middleware("http")
    async def fixture_header(request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path.startswith("/local/") and path not in REAL_DATA_PATHS:
            response.headers["X-GrainVision-Fixture"] = "synthetic"
        return response

    app.include_router(make_router())
    app.router.default = static_fallback(settings.kiosk_dist_dir)
    original_openapi = app.openapi

    def contract_openapi():
        schema = original_openapi()
        schema["info"]["x-contract-status"] = "proposed"
        schema["info"]["x-accepted-version"] = ACCEPTED_API_VERSION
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

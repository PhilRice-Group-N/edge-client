"""Local contract v0.4.0 (proposed): the accepted v0.1.0, the sync queue status (#8), the
device credential state (#12) and the session's api-server sample (#13).

Sessions, pairs, training, media and local stats use local storage and the capture backend
(EDGE-M1-03 #6). Registration reads the credential enrolled at the device console (#12); the
secret never crosses this API. Regions and settings still return synthetic fixtures.
"""

import logging
import re
from collections.abc import Iterator
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session as Db
from starlette.responses import Response as StarletteResponse

from edge import __version__, identity, sessions
from edge.api.local import schemas as s
from edge.api.local.errors import LocalApiError, error_docs
from edge.api.local.errors import ServiceErrorCode as Code
from edge.api.local.fixtures import payload
from edge.capture import capture_pair as capture_into
from edge.hal import CaptureBusy, CaptureFailed
from edge.qc import CaptureQcFailed
from edge.sessions import TRAINING_SESSION_ID, SampleMissing, SessionClosed, SessionNotFound
from edge.storage.models import CaptureSession, ImagePair
from edge.sync.status import queue_status

logger = logging.getLogger(__name__)
router = APIRouter()
FIXTURE_HEADER = {"X-GrainVision-Fixture": "synthetic"}
IDENTIFIER = r"^[A-Za-z0-9_-]{1,64}$"
# The served blob is pair data, never a page: block scripts even in an SVG opened directly.
MEDIA_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
    "X-Content-Type-Options": "nosniff",
}


def get_db(request: Request) -> Iterator[Db]:
    with Db(request.app.state.engine) as db:
        yield db


DbDep = Annotated[Db, Depends(get_db)]


def wake_sync(request: Request) -> None:
    """Let the outbox worker look for due entries now (a no-op while sync is disabled)."""
    worker = request.app.state.sync_worker
    if worker is not None:
        worker.wake()


NOT_ENROLLED = (
    "Enroll this device at its console (python -m edge.identity enroll), then restart the service"
)


def device_of(credential: identity.Credential, region_id: str) -> dict:
    return {
        "id": credential.device_id,
        "name": "GrainVision edge",
        "regionId": region_id,
        "mode": "production",
    }


def device_state(request: Request) -> str:
    worker = request.app.state.sync_worker
    if worker is not None and worker.unauthorized:
        return "unauthorized"
    return "registered" if request.app.state.credential else "unregistered"


def qc_failed(exc: CaptureQcFailed) -> LocalApiError:
    # The v0.1.0 envelope has no reasons field: the causes ride in the message.
    return LocalApiError(422, Code.CAPTURE_QC_FAILED, f"Capture QC failed: {exc}")


def as_uuid(value: str | None) -> UUID | None:
    try:
        return UUID(value) if value else None
    except ValueError:
        return None


def pair_dto(pair: ImagePair, index: int) -> s.CapturePair:
    # shortcut: v0.1.0 can only say "synthetic"; genuine pairs need contract v0.2.0 first.
    if not pair.is_synthetic:
        raise RuntimeError("genuine pairs cannot be served by /local v0.1.0")
    return s.CapturePair(
        id=str(pair.id),
        index=index,
        captured_at=pair.captured_at,
        rgb_url=f"/local/media/pairs/{pair.id}/rgb",
        nir_url=f"/local/media/pairs/{pair.id}/nir",
        source="synthetic",
    )


def session_dto(db: Db, session: CaptureSession) -> s.Session:
    return s.Session(
        id=str(session.id),
        operator_name=session.operator_name,
        name=session.name,
        variety=session.variety,
        storage_label=session.storage_label,
        pairs=[pair_dto(p, i) for i, p in enumerate(sessions.pairs(db, session.id), start=1)],
    )


@router.get("/health", response_model=s.Health, operation_id="local_health")
def health(request: Request) -> dict:
    from edge.api.local import LOCAL_API_VERSION

    dist = request.app.state.settings.kiosk_dist_dir
    return {
        "status": "ok",
        "service": "grainvision-edge",
        "version": __version__,
        "apiVersion": LOCAL_API_VERSION,
        "contractStatus": "proposed",
        "dataSource": "fixture",
        "kioskUi": "available" if (dist / "index.html").is_file() else "missing",
        "lanListener": "disabled",
    }


@router.get(
    "/sync/status",
    response_model=s.SyncStatus,
    operation_id="sync_status",
    openapi_extra={"x-edge-services": "sync.status"},
    description=(
        "Proposed in v0.2.0 (EDGE-M1-05 #8). Real outbox state, not a fixture: what is held, "
        "queued for sync, acknowledged or halted for review. It never reports inference. "
        "v0.3.0 (#12) adds `device`: `unauthorized` means the server refused the credential, "
        "sync is paused with every entry kept, and the device must be enrolled again."
    ),
)
def sync_status(request: Request, db: DbDep) -> dict:
    worker = request.app.state.sync_worker
    return {
        **queue_status(db),
        "device": device_state(request),
        "sync": "enabled" if worker else "disabled",
        "connection": worker.connection if worker else "unknown",
        "inference": "none",
        "last_error": worker.last_error if worker else None,
    }


@router.get(
    "/device/registration",
    response_model=s.Registration,
    operation_id="device_getRegistration",
    openapi_extra={"x-edge-services": "device.getRegistration"},
)
def get_registration(request: Request, response: Response):
    response.headers.update(FIXTURE_HEADER)
    credential = request.app.state.credential
    region_id = identity.load_region(request.app.state.settings.data_dir)
    if credential is None or region_id is None:
        return {"device": None}
    return {"device": device_of(credential, region_id)}


@router.get(
    "/regions",
    response_model=list[s.Region],
    operation_id="device_listRegions",
    openapi_extra={"x-edge-services": "device.listRegions"},
    responses=error_docs((503, Code.UNREACHABLE)),
    description="The 17 synthetic region fixtures from kiosk-ui/src/services/mock/fixtures.ts.",
)
def list_regions(response: Response):
    response.headers.update(FIXTURE_HEADER)
    return payload("device_listRegions")


@router.post(
    "/device/register",
    status_code=201,
    response_model=s.Device,
    operation_id="device_register",
    openapi_extra={"x-edge-services": "device.register"},
    responses=error_docs((409, Code.INVALID), (422, Code.INVALID), (503, Code.UNREACHABLE)),
    description=(
        "Stores the kiosk's region filter for the device enrolled at the console (ADR-007: "
        "regions are filters only). 409 if no credential is enrolled."
    ),
)
def register(body: s.RegisterRequest, request: Request, response: Response):
    if body.region_id not in {r["id"] for r in payload("device_listRegions")}:
        raise LocalApiError(422, Code.INVALID, "Unknown region")
    credential = request.app.state.credential
    if credential is None:
        raise LocalApiError(409, Code.INVALID, NOT_ENROLLED)
    identity.save_region(request.app.state.settings.data_dir, body.region_id)
    response.headers.update(FIXTURE_HEADER)
    return device_of(credential, body.region_id)


@router.post(
    "/device/claim",
    response_model=s.Device,
    operation_id="device_claim",
    openapi_extra={"x-edge-services": "device.claim"},
    responses=error_docs((409, Code.INVALID), (422, Code.INVALID)),
    description=(
        "Always 409: credentials are provisioned by the server and enrolled at the device "
        "console, never through the browser (#12)."
    ),
)
def claim(body: s.ClaimRequest):
    raise LocalApiError(409, Code.INVALID, NOT_ENROLLED)


@router.delete(
    "/device/registration",
    status_code=204,
    operation_id="device_reset",
    openapi_extra={"x-edge-services": "device.reset"},
    description="Forgets the region filter. The credential stays: clear it at the console.",
)
def reset(request: Request, response: Response):
    # Forgets the region filter only; the credential is cleared at the console (#12).
    identity.clear_region(request.app.state.settings.data_dir)
    response.headers.update(FIXTURE_HEADER)


@router.post(
    "/sessions/{sessionId}/pairs",
    status_code=201,
    response_model=s.CapturePair,
    operation_id="capture_capturePair",
    openapi_extra={"x-edge-services": "capture.capturePair"},
    responses=error_docs(
        (404, Code.NOT_FOUND),
        (422, Code.INVALID),
        (422, Code.CAPTURE_QC_FAILED),
        (409, Code.INVALID),
        (504, Code.CAPTURE_TIMEOUT),
        (503, Code.UNREACHABLE),
    ),
)
def capture_pair(
    request: Request,
    db: DbDep,
    sessionId: str = Path(pattern=IDENTIFIER),
    body: s.CaptureRequest | None = None,
):
    session_id = as_uuid(sessionId)
    if session_id is None:
        raise LocalApiError(404, Code.NOT_FOUND, "Session not found")
    replace = as_uuid(body.replace_pair_id) if body else None
    state = request.app.state
    try:
        pair, index = capture_into(
            db, state.blobs, state.backend, state.qc, session_id, replace_pair_id=replace
        )
    except CaptureQcFailed as exc:
        raise qc_failed(exc) from None
    except SessionNotFound:
        raise LocalApiError(404, Code.NOT_FOUND, "Session not found") from None
    except SessionClosed:
        raise LocalApiError(409, Code.INVALID, "Session is already submitted") from None
    except SampleMissing:
        raise LocalApiError(422, Code.INVALID, "Session has no sample") from None
    except CaptureBusy:
        raise LocalApiError(409, Code.INVALID, "A capture is already in progress") from None
    except CaptureFailed:
        logger.exception("Capture failed")
        raise LocalApiError(503, Code.UNREACHABLE, "Capture source failed") from None
    return pair_dto(pair, index)


@router.get(
    "/capture/button-events",
    response_model=s.ButtonEvents,
    operation_id="capture_onButtonPress",
    openapi_extra={"x-edge-services": "capture.onButtonPress"},
    responses=error_docs((422, Code.INVALID)),
    description=(
        "Polling transport (#9): the kiosk polls while a capture screen is open. Returns the kept "
        "presses with id > `after` (the last 100) and the new cursor; a cursor past the end "
        "restarts at 0."
    ),
)
def button_events(request: Request, after: int = Query(default=0, ge=0)):
    events, cursor = request.app.state.backend.button_events(after)
    return s.ButtonEvents(
        events=[s.ButtonEvent(id=i, pressed_at=at) for i, at in events], cursor=cursor
    )


@router.post(
    "/sessions",
    status_code=201,
    response_model=s.Session,
    operation_id="sessions_create",
    openapi_extra={"x-edge-services": "sessions.create"},
    responses=error_docs((422, Code.INVALID), (503, Code.UNREACHABLE)),
)
def create_session(body: s.CreateSessionRequest, db: DbDep):
    now = datetime.now().astimezone()
    base = re.sub(r"[^A-Za-z0-9._-]", "-", re.sub(r"\s+", "-", body.variety or "Session"))
    session = CaptureSession(
        sample_id=body.sample_id,
        name=body.name,
        operator_name=body.operator_name,
        variety=body.variety,
        storage_label=f"{base}_{now:%Y%m%d_%H%M%S}",
    )
    db.add(session)
    db.commit()
    return session_dto(db, session)


@router.delete(
    "/sessions/{sessionId}/pairs/{pairId}",
    response_model=s.Session,
    operation_id="sessions_deletePair",
    openapi_extra={"x-edge-services": "sessions.deletePair"},
    responses=error_docs((404, Code.NOT_FOUND), (409, Code.INVALID), (503, Code.UNREACHABLE)),
)
def delete_pair(
    request: Request,
    db: DbDep,
    sessionId: str = Path(pattern=IDENTIFIER),
    pairId: str = Path(pattern=IDENTIFIER),
):
    session_id, pair_id = as_uuid(sessionId), as_uuid(pairId)
    try:
        with request.app.state.backend.locked():
            if session_id is None:
                raise SessionNotFound
            if pair_id is None:  # a well-formed id no pair can have: the session is unchanged
                session = sessions.get_open(db, session_id)
            else:
                session = sessions.delete_pair(db, session_id, pair_id)
            return session_dto(db, session)
    except SessionNotFound:
        raise LocalApiError(404, Code.NOT_FOUND, "Session not found") from None
    except (SessionClosed, CaptureBusy):
        raise LocalApiError(409, Code.INVALID, "Session cannot change now") from None


@router.delete(
    "/sessions/{sessionId}",
    status_code=204,
    operation_id="sessions_discard",
    openapi_extra={"x-edge-services": "sessions.discard"},
    responses=error_docs((422, Code.INVALID)),
)
def discard(request: Request, db: DbDep, sessionId: str = Path(pattern=IDENTIFIER)):
    session_id = as_uuid(sessionId)
    if session_id is not None:
        with request.app.state.backend.locked(wait=True):  # captures are short: wait, not 409
            sessions.discard(db, session_id)


@router.post(
    "/sessions/{sessionId}/submit",
    response_model=s.SubmitResult,
    operation_id="submission_submit",
    openapi_extra={"x-edge-services": "submission.submit"},
    responses=error_docs((409, Code.INVALID), (500, Code.SUBMIT_FAILED)),
    description=(
        "Fixture reports queued for sync only. It does not produce results or run inference. "
        "The client emits saving before the request and queued on success."
    ),
)
def submit(request: Request, db: DbDep, sessionId: str = Path(pattern=IDENTIFIER)):
    session_id = as_uuid(sessionId)
    try:
        with request.app.state.backend.locked():
            if session_id is None:
                raise SessionNotFound
            queued = sessions.submit(db, session_id)
    except (SessionNotFound, SessionClosed, CaptureBusy):
        raise LocalApiError(409, Code.INVALID, "Session cannot be submitted") from None
    wake_sync(request)  # the rows were released and committed: upload now, not at the next poll
    return s.SubmitResult(queued_pairs=queued, step="queued")


@router.post(
    "/training/pairs",
    status_code=201,
    response_model=s.CapturePair,
    operation_id="training_capturePair",
    openapi_extra={"x-edge-services": "training.capturePair"},
    responses=error_docs(
        (504, Code.CAPTURE_TIMEOUT), (422, Code.CAPTURE_QC_FAILED), (422, Code.INVALID)
    ),
    description="v0.4.0: 422 `invalid` when no training sample is configured.",
)
def training_capture(request: Request, db: DbDep):
    state = request.app.state
    try:
        pair, index = capture_into(
            db,
            state.blobs,
            state.backend,
            state.qc,
            TRAINING_SESSION_ID,
            training=True,
            training_sample_id=state.settings.training_sample_id,
        )
    except CaptureQcFailed as exc:
        raise qc_failed(exc) from None
    except SampleMissing:
        raise LocalApiError(422, Code.INVALID, "No training sample is configured") from None
    except (CaptureBusy, CaptureFailed):
        # v0.1.0 documents only capture_timeout here; the kiosk already retries on it.
        logger.warning("Training capture did not complete", exc_info=True)
        raise LocalApiError(504, Code.CAPTURE_TIMEOUT, "Capture did not complete") from None
    wake_sync(request)  # training pairs are queued unheld
    return pair_dto(pair, index)


@router.get(
    "/training/stats",
    response_model=s.TrainingStats,
    operation_id="training_stats",
    openapi_extra={"x-edge-services": "training.stats"},
)
def training_stats(db: DbDep):
    captured, last = db.execute(
        select(func.count(), func.max(ImagePair.captured_at)).where(
            ImagePair.session_id == TRAINING_SESSION_ID
        )
    ).one()
    return s.TrainingStats(captured=captured, saved_for_export=captured, last=last)


@router.get(
    "/settings/config",
    response_model=s.EdgeConfig,
    operation_id="settings_getConfig",
    openapi_extra={"x-edge-services": "settings.getConfig"},
    responses=error_docs((503, Code.UNREACHABLE)),
    description=(
        "`deviceId` and `deviceSecretSet` reflect the enrolled credential (#12); the other "
        "fields are synthetic fixtures."
    ),
)
def get_config(request: Request, response: Response):
    response.headers.update(FIXTURE_HEADER)
    credential = request.app.state.credential
    config = payload("settings_getConfig")
    if credential is not None:
        config["deviceId"] = credential.device_id
    return config | {"deviceSecretSet": credential is not None}


@router.patch(
    "/settings/config",
    status_code=204,
    operation_id="settings_saveConfig",
    openapi_extra={"x-edge-services": "settings.saveConfig"},
    responses=error_docs((422, Code.INVALID), (500, Code.SAVE_FAILED)),
    description=(
        "Validates and discards input. No configuration is stored. Synthetic fixture mode. "
        "The device secret is never accepted here: it is enrolled at the device console (#12)."
    ),
)
def save_config(body: s.SaveConfigRequest, response: Response):
    response.headers.update(FIXTURE_HEADER)


@router.get(
    "/settings/local-stats",
    response_model=s.LocalStats,
    operation_id="settings_localStats",
    openapi_extra={"x-edge-services": "settings.localStats"},
)
def local_stats(db: DbDep):
    return s.LocalStats(pairs_on_disk=db.scalar(select(func.count()).select_from(ImagePair)))


@router.get(
    "/media/pairs/{pairId}/{channel}",
    operation_id="local_media",
    responses=error_docs((404, Code.NOT_FOUND)),
)
def media(
    request: Request,
    db: DbDep,
    pairId: str = Path(pattern=IDENTIFIER),
    channel: str = Path(pattern=r"^(rgb|nir)$"),
):
    pair_id = as_uuid(pairId)
    pair = db.get(ImagePair, pair_id) if pair_id else None
    if pair is None:
        raise LocalApiError(404, Code.NOT_FOUND, "Media not found")
    digest = pair.rgb_sha256 if channel == "rgb" else pair.nir_sha256
    try:
        data = request.app.state.blobs.path(digest).read_bytes()
    except FileNotFoundError:
        raise LocalApiError(404, Code.NOT_FOUND, "Media not found") from None
    return StarletteResponse(data, media_type=media_type(data), headers=MEDIA_HEADERS)


def media_type(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.lstrip().startswith((b"<svg", b"<?xml")):
        return "image/svg+xml"
    return "application/octet-stream"

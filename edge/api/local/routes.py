"""Stateless synthetic responses for the accepted local contract v0.1.0."""

import re
from datetime import datetime

from fastapi import APIRouter, Path, Query, Request, Response
from starlette.responses import Response as StarletteResponse

from edge import __version__
from edge.api.local import schemas as s
from edge.api.local.errors import LocalApiError, error_docs
from edge.api.local.errors import ServiceErrorCode as Code
from edge.api.local.fixtures import payload

router = APIRouter()
FIXTURE_HEADER = {"X-GrainVision-Fixture": "synthetic"}
IDENTIFIER = r"^[A-Za-z0-9_-]{1,64}$"
DEMO_SESSION = "fixture-session-1"
DEMO_PAIR = "fixture-pair-1"


def synthetic(operation_id: str, **changes):
    value = payload(operation_id)
    value.update(changes)
    return value


def known_session(session_id: str) -> None:
    if session_id != DEMO_SESSION:
        raise LocalApiError(404, Code.NOT_FOUND, "Session not found")


@router.get("/health", response_model=s.Health, operation_id="local_health")
def health(request: Request) -> dict:
    from edge.api.local import LOCAL_API_VERSION

    dist = request.app.state.settings.kiosk_dist_dir
    return {
        "status": "ok",
        "service": "grainvision-edge",
        "version": __version__,
        "apiVersion": LOCAL_API_VERSION,
        "contractStatus": "accepted",
        "dataSource": "fixture",
        "kioskUi": "available" if (dist / "index.html").is_file() else "missing",
        "lanListener": "disabled",
    }


@router.get(
    "/device/registration",
    response_model=s.Registration,
    operation_id="device_getRegistration",
    openapi_extra={"x-edge-services": "device.getRegistration"},
)
def get_registration(response: Response):
    response.headers.update(FIXTURE_HEADER)
    return payload("device_getRegistration")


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
    responses=error_docs((422, Code.INVALID), (503, Code.UNREACHABLE)),
)
def register(body: s.RegisterRequest, response: Response):
    if body.region_id not in {r["id"] for r in payload("device_listRegions")}:
        raise LocalApiError(422, Code.INVALID, "Unknown region")
    response.headers.update(FIXTURE_HEADER)
    return synthetic("device_register", regionId=body.region_id)


@router.post(
    "/device/claim",
    response_model=s.Device,
    operation_id="device_claim",
    openapi_extra={"x-edge-services": "device.claim"},
    responses=error_docs((422, Code.INVALID), (404, Code.NOT_FOUND), (503, Code.UNREACHABLE)),
)
def claim(body: s.ClaimRequest, response: Response):
    device_id = str(body.device_id).lower()
    if device_id == "00000000-0000-0000-0000-000000000000":
        raise LocalApiError(404, Code.NOT_FOUND, "Device not found")
    response.headers.update(FIXTURE_HEADER)
    return synthetic("device_claim", id=device_id)


@router.delete(
    "/device/registration",
    status_code=204,
    operation_id="device_reset",
    openapi_extra={"x-edge-services": "device.reset"},
)
def reset(response: Response):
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
    response: Response,
    sessionId: str = Path(pattern=IDENTIFIER),
    body: s.CaptureRequest | None = None,
):
    known_session(sessionId)
    body = body or s.CaptureRequest()
    pair = payload("capture_capturePair")
    if body.replace_pair_id == DEMO_PAIR:
        pair["index"] = 1
    response.headers.update(FIXTURE_HEADER)
    return pair


@router.get(
    "/capture/button-events",
    response_model=s.ButtonEvents,
    operation_id="capture_onButtonPress",
    openapi_extra={"x-edge-services": "capture.onButtonPress"},
    responses=error_docs((422, Code.INVALID)),
    description=(
        "Provisional polling transport; #9 chooses polling or SSE. Synthetic empty event list."
    ),
)
def button_events(response: Response, after: int = Query(default=0, ge=0)):
    response.headers.update(FIXTURE_HEADER)
    return synthetic("capture_onButtonPress", cursor=after)


@router.post(
    "/sessions",
    status_code=201,
    response_model=s.Session,
    operation_id="sessions_create",
    openapi_extra={"x-edge-services": "sessions.create"},
    responses=error_docs((422, Code.INVALID), (503, Code.UNREACHABLE)),
)
def create_session(body: s.CreateSessionRequest, response: Response):
    now = datetime.now().astimezone()
    base = re.sub(r"[^A-Za-z0-9._-]", "-", re.sub(r"\s+", "-", body.variety or "Session"))
    label = f"{base}_{now:%Y%m%d_%H%M%S}"
    response.headers.update(FIXTURE_HEADER)
    return synthetic(
        "sessions_create",
        operatorName=body.operator_name,
        name=body.name,
        variety=body.variety,
        storageLabel=label,
    )


@router.delete(
    "/sessions/{sessionId}/pairs/{pairId}",
    response_model=s.Session,
    operation_id="sessions_deletePair",
    openapi_extra={"x-edge-services": "sessions.deletePair"},
    responses=error_docs((404, Code.NOT_FOUND), (409, Code.INVALID), (503, Code.UNREACHABLE)),
)
def delete_pair(
    response: Response,
    sessionId: str = Path(pattern=IDENTIFIER),
    pairId: str = Path(pattern=IDENTIFIER),
):
    known_session(sessionId)
    session = payload("sessions_deletePair")
    if pairId == DEMO_PAIR:
        session["pairs"] = []
    response.headers.update(FIXTURE_HEADER)
    return session


@router.delete(
    "/sessions/{sessionId}",
    status_code=204,
    operation_id="sessions_discard",
    openapi_extra={"x-edge-services": "sessions.discard"},
    responses=error_docs((422, Code.INVALID)),
)
def discard(response: Response, sessionId: str = Path(pattern=IDENTIFIER)):
    response.headers.update(FIXTURE_HEADER)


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
def submit(response: Response, sessionId: str = Path(pattern=IDENTIFIER)):
    if sessionId != DEMO_SESSION:
        raise LocalApiError(409, Code.INVALID, "Session cannot be submitted")
    response.headers.update(FIXTURE_HEADER)
    return payload("submission_submit")


@router.post(
    "/training/pairs",
    status_code=201,
    response_model=s.CapturePair,
    operation_id="training_capturePair",
    openapi_extra={"x-edge-services": "training.capturePair"},
    responses=error_docs((504, Code.CAPTURE_TIMEOUT), (422, Code.CAPTURE_QC_FAILED)),
)
def training_capture(response: Response):
    response.headers.update(FIXTURE_HEADER)
    return payload("training_capturePair")


@router.get(
    "/training/stats",
    response_model=s.TrainingStats,
    operation_id="training_stats",
    openapi_extra={"x-edge-services": "training.stats"},
)
def training_stats(response: Response):
    response.headers.update(FIXTURE_HEADER)
    return payload("training_stats")


@router.get(
    "/settings/config",
    response_model=s.EdgeConfig,
    operation_id="settings_getConfig",
    openapi_extra={"x-edge-services": "settings.getConfig"},
    responses=error_docs((503, Code.UNREACHABLE)),
)
def get_config(response: Response):
    response.headers.update(FIXTURE_HEADER)
    return payload("settings_getConfig")


@router.patch(
    "/settings/config",
    status_code=204,
    operation_id="settings_saveConfig",
    openapi_extra={"x-edge-services": "settings.saveConfig"},
    responses=error_docs((422, Code.INVALID), (500, Code.SAVE_FAILED)),
    description=(
        "Validates and discards input. No configuration or secret is stored. "
        "Synthetic fixture mode."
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
def local_stats(response: Response):
    response.headers.update(FIXTURE_HEADER)
    return payload("settings_localStats")


@router.get(
    "/media/pairs/{pairId}/{channel}",
    operation_id="local_media",
    responses=error_docs((404, Code.NOT_FOUND)),
)
def media(pairId: str = Path(pattern=IDENTIFIER), channel: str = Path(pattern=r"^(rgb|nir)$")):
    if pairId not in {"fixture-pair-1", "fixture-pair-2", "fixture-training-pair-1"}:
        raise LocalApiError(404, Code.NOT_FOUND, "Media not found")
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="160">'
        '<rect width="320" height="160" fill="#ddd"/>'
        '<text x="20" y="70">SYNTHETIC FIXTURE</text>'
        f'<text x="20" y="100">{channel.upper()}</text></svg>'
    )
    return StarletteResponse(svg, media_type="image/svg+xml", headers=FIXTURE_HEADER)

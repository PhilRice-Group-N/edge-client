"""The existing kiosk service error codes and safe HTTP envelopes."""

import logging
from enum import StrEnum

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

logger = logging.getLogger(__name__)


class ServiceErrorCode(StrEnum):
    UNREACHABLE = "unreachable"
    NOT_FOUND = "not_found"
    CAPTURE_TIMEOUT = "capture_timeout"
    CAPTURE_QC_FAILED = "capture_qc_failed"
    SUBMIT_FAILED = "submit_failed"
    SAVE_FAILED = "save_failed"
    INVALID = "invalid"


class ErrorDetail(BaseModel):
    code: ServiceErrorCode
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class LocalApiError(Exception):
    def __init__(self, status_code: int, code: ServiceErrorCode, message: str):
        self.status_code = status_code
        self.code = code
        self.message = message


def error_response(
    status_code: int, code: ServiceErrorCode, message: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
        headers=headers,
    )


async def local_error_handler(_request: Request, exc: LocalApiError) -> JSONResponse:
    return error_response(exc.status_code, exc.code, exc.message)


async def validation_error_handler(_request: Request, _exc: RequestValidationError) -> JSONResponse:
    return error_response(422, ServiceErrorCode.INVALID, "Invalid request")


async def http_error_handler(_request: Request, exc: HTTPException) -> JSONResponse:
    code = ServiceErrorCode.NOT_FOUND if exc.status_code == 404 else ServiceErrorCode.INVALID
    message = "Not found" if code == ServiceErrorCode.NOT_FOUND else "Invalid request"
    return error_response(exc.status_code, code, message, headers=exc.headers)


async def unexpected_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled edge request error", exc_info=exc)
    return error_response(500, ServiceErrorCode.UNREACHABLE, "Edge service unavailable")


def error_docs(*items: tuple[int, ServiceErrorCode]) -> dict[int, dict]:
    result = {}
    for status, code in items:
        if status not in result:
            result[status] = {
                "model": ErrorResponse,
                "description": code.value,
                "content": {"application/json": {"examples": {}}},
            }
        result[status]["content"]["application/json"]["examples"][code.value] = {
            "value": {"error": {"code": code.value, "message": "Request failed"}}
        }
    return result

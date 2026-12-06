"""Same-origin kiosk bundle fallback with strict local API separation."""

from pathlib import Path

from starlette.responses import PlainTextResponse
from starlette.staticfiles import StaticFiles

from edge.api.local.errors import ServiceErrorCode, error_response


def static_fallback(dist: Path):
    static = StaticFiles(directory=dist, html=True, check_dir=False)

    async def fallback(scope, receive, send):
        path = scope["path"]
        if path == "/local" or path.startswith("/local/"):
            response = error_response(404, ServiceErrorCode.NOT_FOUND, "Not found")
        elif not (dist / "index.html").is_file():
            response = PlainTextResponse(
                'kiosk-ui bundle not built: run "npm ci && npm run build" in kiosk-ui/',
                status_code=503,
            )
        else:
            await static(scope, receive, send)
            return
        await response(scope, receive, send)

    return fallback

"""Start the loopback-only service."""

import logging
import sys

import uvicorn
from pydantic import ValidationError
from pydantic_settings import SettingsError

from edge.app import create_app
from edge.settings import Settings


def main() -> int:
    try:
        settings = Settings()
    except ValidationError as exc:
        print(
            "Invalid edge settings: " + "; ".join(e["msg"] for e in exc.errors()), file=sys.stderr
        )
        return 2
    except SettingsError:
        print("Invalid edge settings", file=sys.stderr)
        return 2
    # uvicorn configures only its own loggers; the outbox log is QA-API-05 recovery evidence.
    logging.basicConfig(
        level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
        server_header=False,
        proxy_headers=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

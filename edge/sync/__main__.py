"""CLI for submitting and inspecting hybrid host inference runs (/v1/edge/runs)."""

from __future__ import annotations

import argparse
import json
import sys
from uuid import UUID

from edge import identity
from edge.settings import Settings
from edge.sync.client import SyncClient


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    enq = sub.add_parser("enqueue-run", help="Submit POST /v1/edge/runs for a synced pair.")
    enq.add_argument("--pair-id", type=UUID, required=True)
    enq.add_argument("--model-artifact-id", type=UUID, default=None)
    enq.add_argument("--idempotency-key", type=str, default=None)
    enq.add_argument(
        "--paradigm",
        choices=("paradigm_1_end_to_end", "paradigm_2_modular_nir"),
        default="paradigm_1_end_to_end",
    )

    get_p = sub.add_parser("get-run", help="Read GET /v1/edge/runs/{run_id}.")
    get_p.add_argument("--run-id", type=UUID, required=True)
    get_p.add_argument("--limit", type=int, default=100)
    get_p.add_argument("--projection", choices=("full", "summary"), default="full")

    args = parser.parse_args(argv)
    settings = Settings()
    if not settings.sync_url:
        print("GV_EDGE_SYNC_URL is required.", file=sys.stderr)
        return 1
    cred = identity.load(settings.data_dir)
    if cred is None:
        print("Device is not enrolled; run python -m edge.identity first.", file=sys.stderr)
        return 1

    client = SyncClient(
        settings.sync_url,
        device_id=cred.device_id,
        device_token=cred.token.get_secret_value(),
        timeout=settings.sync_timeout_seconds,
    )
    try:
        if args.command == "enqueue-run":
            model_id = args.model_artifact_id or settings.hybrid_model_artifact_id
            if model_id is None:
                print(
                    "Set GV_EDGE_HYBRID_MODEL_ARTIFACT_ID or pass --model-artifact-id.",
                    file=sys.stderr,
                )
                return 1
            key = args.idempotency_key or f"hybrid:{args.pair_id}:{model_id}"
            out = client.enqueue_run(
                image_pair_id=str(args.pair_id),
                model_artifact_id=str(model_id),
                idempotency_key=key,
                quantification_paradigm=args.paradigm,
            )
        else:
            out = client.get_run(
                str(args.run_id), limit=args.limit, projection=args.projection
            )
        print(json.dumps(out, indent=2))
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())

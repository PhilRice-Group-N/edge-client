"""Tests for hybrid host inference submission (/v1/edge/runs)."""

from __future__ import annotations

import json
from uuid import uuid4

import httpx

from edge.settings import Settings
from edge.sync.client import SyncClient


def test_settings_hybrid_model_artifact_id(monkeypatch):
    mid = uuid4()
    monkeypatch.setenv("GV_EDGE_HYBRID_MODEL_ARTIFACT_ID", str(mid))
    s = Settings(_env_file=None)
    assert s.hybrid_model_artifact_id == mid


def test_sync_client_enqueue_and_get_run():
    seen: list[tuple[str, str, dict | None]] = []
    run_id = str(uuid4())
    job_id = str(uuid4())
    pair_id = str(uuid4())
    model_id = str(uuid4())

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1/edge/runs":
            payload = json.loads(request.content.decode())
            seen.append((request.method, request.url.path, payload))
            assert request.headers["X-Device-ID"] == "dev-1"
            assert request.headers["X-Device-Token"] == "tok-1"
            return httpx.Response(
                202, json={"job_id": job_id, "run_id": run_id, "status": "queued"}
            )
        if request.method == "GET" and request.url.path == f"/v1/edge/runs/{run_id}":
            seen.append((request.method, request.url.path, dict(request.url.params)))
            return httpx.Response(
                200,
                json={
                    "run_id": run_id,
                    "job_id": job_id,
                    "image_pair_id": pair_id,
                    "inference_location": "hybrid_host_api",
                    "status": "succeeded",
                },
            )
        return httpx.Response(404)

    client = SyncClient(
        "http://127.0.0.1:8001",
        device_id="dev-1",
        device_token="tok-1",
        transport=httpx.MockTransport(handler),
    )
    try:
        enq = client.enqueue_run(
            image_pair_id=pair_id,
            model_artifact_id=model_id,
            idempotency_key=f"hybrid:{pair_id}:{model_id}",
        )
        assert enq["run_id"] == run_id
        got = client.get_run(run_id, limit=10, projection="summary")
        assert got["status"] == "succeeded"
        assert seen[0][2]["model_artifact_id"] == model_id
        assert seen[1][2] == {"limit": "10", "projection": "summary"}
    finally:
        client.close()

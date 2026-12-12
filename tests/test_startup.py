import os
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

import pytest
from fastapi.testclient import TestClient

from edge import __main__
from edge.app import create_app
from edge.settings import Settings


def test_factory_without_env_or_dist(monkeypatch, tmp_path):
    for key in list(os.environ):
        if key.startswith("GV_EDGE_"):
            monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "edge.app.Settings",
        lambda: Settings(
            kiosk_dist_dir=tmp_path / "missing", data_dir=tmp_path / "data", _env_file=None
        ),
    )
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        body = client.get("/local/health").json()
    assert body["kioskUi"] == "missing"


@pytest.mark.parametrize("port", [None, "8010"])
def test_main_binding(monkeypatch, port):
    monkeypatch.delenv("GV_EDGE_HOST", raising=False)
    monkeypatch.delenv("GV_EDGE_LAN_ENABLED", raising=False)
    if port is None:
        monkeypatch.delenv("GV_EDGE_PORT", raising=False)
    else:
        monkeypatch.setenv("GV_EDGE_PORT", port)
    calls = []
    monkeypatch.setattr(__main__.uvicorn, "run", lambda *args, **kwargs: calls.append(kwargs))
    assert __main__.main() == 0
    assert (calls[0]["host"], calls[0]["port"]) == ("127.0.0.1", int(port or 8000))


@pytest.mark.parametrize(
    "key,value", [("GV_EDGE_HOST", "0.0.0.0"), ("GV_EDGE_LAN_ENABLED", "true")]
)
def test_main_refuses_unsafe_bind(monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    monkeypatch.setattr(__main__.uvicorn, "run", lambda *args, **kwargs: pytest.fail("ran"))
    assert __main__.main() != 0


def test_main_rejects_malformed_allowed_hosts_without_echo(monkeypatch, capsys):
    marker = "SENTINEL-malformed-hosts-9c2e7b"
    monkeypatch.setenv("GV_EDGE_ALLOWED_HOSTS", marker)
    monkeypatch.setattr(__main__.uvicorn, "run", lambda *args, **kwargs: pytest.fail("ran"))
    assert __main__.main() != 0
    stderr = capsys.readouterr().err
    assert "Invalid edge settings" in stderr
    assert marker not in stderr


def test_process_smoke(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {key: value for key, value in os.environ.items() if not key.startswith("GV_EDGE_")}
    env["GV_EDGE_PORT"] = str(port)
    env["GV_EDGE_DATA_DIR"] = str(tmp_path / "data")
    proc = subprocess.Popen(
        [sys.executable, "-m", "edge"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE
    )
    try:
        deadline = time.monotonic() + 20  # cold start runs migrations; slow on Windows
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                pytest.fail(f"service exited before health check: {proc.stderr.read()!r}")
            try:
                with urlopen(f"http://127.0.0.1:{port}/local/health", timeout=0.5) as response:
                    assert response.status == 200
                    return
            except OSError:
                time.sleep(0.1)
        proc.terminate()
        _, stderr = proc.communicate(timeout=5)
        pytest.fail(f"service did not become healthy within 20 seconds: {stderr!r}")
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)

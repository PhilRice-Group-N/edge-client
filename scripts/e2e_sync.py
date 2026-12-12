"""Edge sync end to end against a real api-server in Docker (EDGE-M2-02 #13).

    python scripts/e2e_sync.py --api-server <api-server checkout with vendor/*.whl>

Builds the api-server's own image from the checkout (``--image`` reuses a built one), runs it
on a free loopback port with a throwaway SQLite database, seeds synthetic rows with
``scripts/e2e/api_server_seed.py``, then runs the gated tests against it:
``tests/test_api_server_sync.py`` (acceptance) and ``tests/test_api_server_auth.py`` (#12).
It prints the exact edge and api-server commits as evidence and removes the container.

Docker is used because the api-server's blob store needs POSIX directory fsync, which Windows
refuses. Device tokens are passed to pytest in its environment and never printed.
"""

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
DB = "/app/var/api.db"  # inside the container; /app/var belongs to the image's user


def run(*args: str, **kwargs) -> str:
    return subprocess.run(args, check=True, capture_output=True, text=True, **kwargs).stdout


def commit(path: Path) -> str:
    try:
        head = run("git", "-C", str(path), "rev-parse", "HEAD").strip()
        dirty = run("git", "-C", str(path), "status", "--porcelain", "--untracked-files=no")
        return head + (" (with uncommitted changes)" if dirty.strip() else "")
    except (subprocess.CalledProcessError, FileNotFoundError):
        marker = path / "SOURCE_COMMIT"  # an exported tree (git archive) records it here
        return marker.read_text().strip() if marker.is_file() else "unknown"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def wait_healthy(url: str, seconds: float = 60) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{url}/v1/health", timeout=2).json().get("status") == "ok":
                return
        except (httpx.HTTPError, ValueError):
            pass
        time.sleep(1)
    raise SystemExit(f"api-server at {url} did not become healthy")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--api-server", type=Path, required=True, help="api-server checkout")
    parser.add_argument("--image", help="use this built image instead of building one")
    parser.add_argument("pytest_args", nargs="*", help="extra pytest arguments")
    args = parser.parse_args(argv)

    api_commit = commit(args.api_server)
    image = args.image or f"gv-api-server-e2e:{api_commit[:12]}"
    if not args.image:
        print(f"building {image} from {args.api_server}")
        run("docker", "build", "-q", "-t", image, str(args.api_server))
    image_id = run("docker", "image", "inspect", "-f", "{{.Id}}", image).strip()

    port = free_port()
    url = f"http://127.0.0.1:{port}"
    pepper = secrets.token_urlsafe(24)
    container = run(
        "docker", "run", "-d", "--rm",
        "-p", f"127.0.0.1:{port}:8000",
        "-v", f"{ROOT / 'scripts' / 'e2e'}:/seed:ro",
        "-e", f"GV_DATABASE_URL=sqlite:///{DB}",
        "-e", "GV_BLOB_ROOT=/app/var/blobs",
        "-e", f"GV_DEVICE_SECRET_PEPPER={pepper}",
        image,
    ).strip()  # fmt: skip
    try:
        seed = json.loads(
            run(
                "docker", "exec", container,
                "python", "/seed/api_server_seed.py", f"sqlite:///{DB}", pepper,
            )
        )  # fmt: skip
        wait_healthy(url)
        env = os.environ | {
            "GV_EDGE_IT_API_URL": url,
            "GV_EDGE_IT_API_DB": DB,
            "GV_EDGE_IT_DOCKER_CONTAINER": container,
            "GV_EDGE_IT_DEVICE_ID": seed["device_id"],
            "GV_EDGE_IT_DEVICE_TOKEN": seed["token"],
            "GV_EDGE_IT_REVOKED_DEVICE_ID": seed["revoked_device_id"],
            "GV_EDGE_IT_REVOKED_TOKEN": seed["revoked_token"],
            "GV_EDGE_IT_SAMPLE_ID": seed["sample_id"],
            "GV_EDGE_IT_TRAINING_SAMPLE_ID": seed["training_sample_id"],
        }
        tests = ["tests/test_api_server_sync.py", "tests/test_api_server_auth.py"]
        print(f"api-server {url} (container {container[:12]}), running {' '.join(tests)}")
        code = subprocess.call(
            [sys.executable, "-m", "pytest", "-v", "-rs", *tests, *args.pytest_args],
            cwd=ROOT,
            env=env,
        )
    finally:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True)

    print("\n--- evidence ---")
    print(f"edge-client  {commit(ROOT)}")
    print(f"api-server   {api_commit}")
    print(f"image        {image} {image_id}")
    print(f"python       {sys.version.split()[0]} on {sys.platform}")
    print(f"result       {'passed' if code == 0 else f'FAILED (pytest exit {code})'}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())

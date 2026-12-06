"""Write or verify the canonical committed local OpenAPI snapshot."""

import argparse
import json
from pathlib import Path

from edge.app import create_app

SNAPSHOT = Path(__file__).with_name("openapi.json")


def canonical_schema() -> str:
    return json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true")
    group.add_argument("--check", action="store_true")
    args = parser.parse_args()
    expected = canonical_schema()
    if args.write:
        SNAPSHOT.write_text(expected, encoding="utf-8")
        print(f"Wrote {SNAPSHOT}")
        return 0
    if not SNAPSHOT.is_file() or SNAPSHOT.read_text(encoding="utf-8") != expected:
        print("OpenAPI snapshot differs; run python -m edge.api.local.openapi --write")
        return 1
    print("OpenAPI snapshot matches")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

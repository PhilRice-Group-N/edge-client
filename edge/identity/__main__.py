"""Device console: ``python -m edge.identity enroll|status|clear [--data-dir DIR]``.

``enroll --device-id UUID`` reads the token from a hidden prompt, or from one stdin line when
stdin is not a terminal, so it never appears in the shell history or the process list.
Restart the edge service afterwards: the sync worker reads the credential at startup.
"""

import argparse
import sys
from getpass import getpass
from pathlib import Path

from edge import identity


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m edge.identity")
    parser.add_argument("command", choices=["enroll", "status", "clear"])
    parser.add_argument("--device-id")
    parser.add_argument("--data-dir", type=Path)
    args = parser.parse_args(argv)
    if args.data_dir is None:
        from edge.settings import Settings

        args.data_dir = Settings().data_dir

    if args.command == "enroll":
        if not args.device_id:
            parser.error("enroll needs --device-id")
        token = getpass("Device token: ") if sys.stdin.isatty() else sys.stdin.readline().strip()
        try:
            credential = identity.Credential.parse(args.device_id, token)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        path = identity.save(args.data_dir, credential)
        print(f"enrolled device {credential.device_id} ({path}); restart the edge service")
        return 0
    if args.command == "status":
        try:
            credential = identity.load(args.data_dir)
        except (ValueError, PermissionError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(f"enrolled: {credential.device_id}" if credential else "not enrolled")
        return 0
    removed = identity.clear(args.data_dir)
    print("credential removed" if removed else "no credential stored")
    return 0


if __name__ == "__main__":
    sys.exit(main())

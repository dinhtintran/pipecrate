"""Command line: `python -m pipecrate_runtime serve | migrate | reset-password USER`."""

from __future__ import annotations

import argparse
import getpass
import logging
import os
import sys

from pipecrate_runtime import auth
from pipecrate_runtime.db import Database
from pipecrate_runtime.settings import Settings, SettingsError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pipecrate-runtime")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="migrate the database, then serve the app")
    serve.add_argument("--host", default="0.0.0.0")
    serve.add_argument("--port", type=int, default=8000)
    commands.add_parser("migrate", help="apply database migrations and exit")
    reset = commands.add_parser("reset-password", help="set a user's password (asks for it)")
    reset.add_argument("username")
    args = parser.parse_args(argv)

    logging.basicConfig(level=os.environ.get("RUNTIME_LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        settings = Settings.from_env()
    except SettingsError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2
    database = Database(settings.database_url)
    database.migrate()

    if args.command == "migrate":
        return 0
    if args.command == "reset-password":
        return _reset_password(database, args.username)

    with database.session() as session:
        auth.ensure_admin(session, settings)
    import uvicorn

    from pipecrate_runtime.app import create_app

    uvicorn.run(create_app(settings, database), host=args.host, port=args.port,
                proxy_headers=False, access_log=False)
    return 0


def _reset_password(database: Database, username: str) -> int:
    password = getpass.getpass("New password: ")
    if password != getpass.getpass("Repeat it: "):
        print("passwords do not match", file=sys.stderr)
        return 1
    try:
        with database.session() as session:
            auth.reset_password(session, username, password)
    except auth.AuthError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"Password for {username!r} changed; all of its sessions were signed out.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

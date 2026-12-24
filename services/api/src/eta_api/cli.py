"""Developer CLI: ``eta-api migrate | create-workspace | create-key | serve | openapi``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config

from eta_api.auth import LOOPBACK_HOSTS, create_api_key
from eta_api.config import get_settings
from eta_api.db import Database
from eta_api.ingest import rebuild_task_timing
from eta_api.models import Workspace

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def alembic_config(database_url: str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def migrate(database_url: str, revision: str = "head") -> None:
    command.upgrade(alembic_config(database_url), revision)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="eta-api")
    sub = parser.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("migrate", help="apply database migrations")
    m.add_argument("--revision", default="head")
    sub.add_parser("downgrade", help="roll back one migration").add_argument(
        "--revision", default="-1"
    )
    w = sub.add_parser("create-workspace", help="create a workspace and print its first API key")
    w.add_argument("workspace_id")
    w.add_argument("--name", default="")
    k = sub.add_parser("create-key", help="create an additional API key for a workspace")
    k.add_argument("workspace_id")
    k.add_argument("--label", default="")
    s = sub.add_parser("serve", help="run the API with uvicorn")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--reload", action="store_true")
    sub.add_parser("openapi", help="print the OpenAPI document as JSON")
    args = parser.parse_args(argv)
    settings = get_settings()

    if args.cmd == "migrate":
        migrate(settings.database_url, args.revision)
        if args.revision == "head":
            with Database(settings.database_url).sessionmaker() as session:
                rebuilt = rebuild_task_timing(session)
            if rebuilt:
                print(f"re-derived timing of {rebuilt} stored task(s)", file=sys.stderr)
        return 0
    if args.cmd == "downgrade":
        command.downgrade(alembic_config(settings.database_url), args.revision)
        return 0
    if args.cmd in ("create-workspace", "create-key"):
        db = Database(settings.database_url)
        with db.sessionmaker() as session:
            if args.cmd == "create-workspace":
                if session.get(Workspace, args.workspace_id) is not None:
                    print(f"workspace {args.workspace_id!r} already exists", file=sys.stderr)
                    return 1
                session.add(Workspace(id=args.workspace_id, name=args.name or args.workspace_id))
                session.flush()
            raw = create_api_key(session, args.workspace_id, getattr(args, "label", "initial"))
            session.commit()
        print(json.dumps({"workspace_id": args.workspace_id, "api_key": raw}))
        print("Store this key now; it is not retrievable later.", file=sys.stderr)
        return 0
    if args.cmd == "serve":
        if settings.auth_mode == "local" and args.host not in LOOPBACK_HOSTS:
            print(
                "refusing to serve local (unauthenticated) mode on a non-loopback host",
                file=sys.stderr,
            )
            return 2
        import uvicorn

        uvicorn.run(
            "eta_api.main:create_app",
            factory=True,
            host=args.host,
            port=args.port,
            reload=args.reload,
            # Live streams end at once when the server is asked to stop. This is for the rest.
            timeout_graceful_shutdown=10,
        )
        return 0
    if args.cmd == "openapi":
        from eta_api.main import create_app

        print(json.dumps(create_app(settings).openapi(), indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

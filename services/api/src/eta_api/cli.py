"""Command line for whoever runs the server. It works on the database directly, so whoever can
start it with access to the database may do everything."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

from eta_api import permissions, retention
from eta_api.auth import (
    DEFAULT_SCOPES,
    LOOPBACK_HOSTS,
    Scope,
    create_api_key,
    parse_scopes,
    scope_names,
)
from eta_api.config import get_settings
from eta_api.db import Database, utcnow
from eta_api.erasure import delete_workspace
from eta_api.ingest import rebuild_task_timing
from eta_api.models import ApiKey, RetentionSettings, Run, Workspace

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def alembic_config(database_url: str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def migrate(database_url: str, revision: str = "head") -> None:
    command.upgrade(alembic_config(database_url), revision)


def _scopes(text: str) -> frozenset[Scope]:
    try:
        return parse_scopes(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def _days(text: str) -> int:
    if text.isdecimal() and 1 <= int(text) <= 3650:
        return int(text)
    raise argparse.ArgumentTypeError("must be a number of days from 1 to 3650")


def _parser() -> argparse.ArgumentParser:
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
    create = sub.add_parser("create-key", help="the same as `keys create`")

    keys = sub.add_parser("keys", help="API keys of workspaces").add_subparsers(
        dest="action", required=True
    )
    for made in (w, create, keys.add_parser("create", help="make a key and print it once")):
        if made is not w:
            made.add_argument("workspace_id")
            made.add_argument("--label", default="", help="to recognise the key in the list")
        made.add_argument(
            "--scopes",
            type=_scopes,
            default=DEFAULT_SCOPES,
            help="comma-separated: ingest (send events), read (see runs and forecasts), admin "
            "(delete, export, settings). Default: ingest,read",
        )
        made.add_argument("--expires-days", type=_days, help="default: does not expire")
    listed = keys.add_parser("list", help="keys with their use, never the keys themselves")
    listed.add_argument("workspace_id", nargs="?")
    keys.add_parser("revoke", help="end a key; it cannot be undone").add_argument(
        "key_id", type=int, help="the id shown by `keys list`"
    )

    of_workspace = sub.add_parser("workspace", help="delete a workspace").add_subparsers(
        dest="action", required=True
    )
    gone = of_workspace.add_parser("delete", help="delete a workspace and everything in it")
    gone.add_argument("workspace_id")
    gone.add_argument("--yes", action="store_true", help="do not ask")

    keep = sub.add_parser("retention", help="delete what is past its period").add_subparsers(
        dest="action", required=True
    )
    keep.add_parser("run", help="delete it now, in all workspaces that set a period")
    for action in keep.choices.values():
        action.add_argument("--workspace", help="only this one")
        action.add_argument("--dry-run", action="store_true", help="only say what would go")

    shared = sub.add_parser(
        "shared-training", help="permission to use a workspace's timing data outside of it"
    )
    shared.add_argument("action", choices=["show", "allow", "withdraw"])
    shared.add_argument("workspace_id")
    shared.add_argument("--yes", action="store_true", help="the workspace agreed to the text")

    s = sub.add_parser("serve", help="run the API with uvicorn")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--reload", action="store_true")
    sub.add_parser("openapi", help="print the OpenAPI document as JSON")
    return parser


def _print(value: Any) -> None:
    print(json.dumps(value, indent=2, default=str))


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 1


def _confirmed(question: str, expected: str) -> bool:
    """Whether somebody at a terminal typed the expected word."""
    if not sys.stdin.isatty():
        print("not confirmed: pass --yes when nobody can be asked", file=sys.stderr)
        return False
    print(question, file=sys.stderr)
    return input("> ").strip() == expected


def _create_key(db: Database, args: argparse.Namespace) -> int:
    expires = args.expires_days
    with db.sessionmaker() as session:
        exists = session.get(Workspace, args.workspace_id) is not None
        if args.cmd == "create-workspace":
            if exists:
                return _fail(f"workspace {args.workspace_id!r} already exists")
            session.add(Workspace(id=args.workspace_id, name=args.name or args.workspace_id))
            session.flush()
        elif not exists:
            return _fail(f"workspace {args.workspace_id!r} does not exist")
        raw = create_api_key(
            session,
            args.workspace_id,
            getattr(args, "label", "initial"),
            args.scopes,
            None if expires is None else utcnow() + timedelta(days=expires),
        )
        session.commit()
    names = scope_names(args.scopes)
    print(json.dumps({"workspace_id": args.workspace_id, "scopes": names, "api_key": raw}))
    print("Store this key now; it is not retrievable later.", file=sys.stderr)
    return 0


def _keys(db: Database, args: argparse.Namespace) -> int:
    if args.action == "create":
        return _create_key(db, args)
    now = utcnow()
    with db.sessionmaker() as session:
        if args.action == "revoke":
            key = session.get(ApiKey, args.key_id)
            if key is None:
                return _fail(f"there is no key {args.key_id}")
            if key.revoked_at is None:
                key.revoked_at = now
                session.commit()
            print(f"key {key.id} of {key.workspace_id!r} is revoked", file=sys.stderr)
            return 0
        query = select(ApiKey).order_by(ApiKey.workspace_id, ApiKey.id)
        if args.workspace_id is not None:
            query = query.where(ApiKey.workspace_id == args.workspace_id)

        def state(key: ApiKey) -> str:
            if key.revoked_at is not None:
                return "revoked"
            return "expired" if key.expires_at is not None and key.expires_at <= now else "valid"

        _print(
            [
                {
                    "key_id": key.id,
                    "workspace_id": key.workspace_id,
                    "label": key.label,
                    "scopes": key.scopes.split(),
                    "state": state(key),
                    "created_at": key.created_at,
                    # Known to the hour only.
                    "last_used_hour": key.last_used_at,
                    "expires_at": key.expires_at,
                    "revoked_at": key.revoked_at,
                }
                for key in session.scalars(query)
            ]
        )
    return 0


def _delete_workspace(db: Database, args: argparse.Namespace) -> int:
    name = args.workspace_id
    with db.sessionmaker() as session:
        if session.get(Workspace, name) is None:
            return _fail(f"workspace {name!r} does not exist")
        here = select(func.count(), func.sum(Run.event_count)).where(Run.workspace_id == name)
        runs, events = session.execute(here).one()
    question = (
        f"This deletes workspace {name!r} with {runs} run(s), {events or 0} event(s), all "
        "forecasts, settings and keys. It cannot be undone. Type the id of the workspace to go on:"
    )
    if not args.yes and not _confirmed(question, name):
        return _fail("nothing was deleted")
    done = delete_workspace(db, name)
    if done is None:
        return _fail(f"workspace {name!r} does not exist")
    _print({"workspace_id": name, "deleted": vars(done)})
    return 0


def _retention(db: Database, args: argparse.Namespace) -> int:
    with db.sessionmaker() as session:
        if args.workspace is not None and session.get(Workspace, args.workspace) is None:
            return _fail(f"workspace {args.workspace!r} does not exist")
        if args.dry_run:
            rules = select(RetentionSettings).order_by(RetentionSettings.workspace_id)
            if args.workspace is not None:
                rules = rules.where(RetentionSettings.workspace_id == args.workspace)
            _print(
                [
                    {
                        "workspace_id": r.workspace_id,
                        "would_delete": vars(
                            retention.preview(session, r.workspace_id, r.run_days, r.forecast_days)
                        ),
                    }
                    for r in session.scalars(rules)
                ]
            )
            return 0
    _print([report.as_dict() for report in retention.apply(db, args.workspace)])
    return 0


def _shared_training(db: Database, args: argparse.Namespace) -> int:
    name = args.workspace_id
    with db.sessionmaker() as session:
        if session.get(Workspace, name) is None:
            return _fail(f"workspace {name!r} does not exist")
        if args.action == "allow":
            text = f"{permissions.STATEMENT}\n\nType yes if workspace {name!r} agreed to this:"
            if not args.yes and not _confirmed(text, "yes"):
                return _fail("nothing was recorded")
        if args.action != "show":
            permissions.decide(session, name, args.action == "allow", "cli")
            session.commit()
        last = permissions.last_decision(session, name)
        _print(
            {
                "workspace_id": name,
                "allowed": permissions.shared_training_allowed(session, name),
                "decided_at": last.decided_at if last else None,
                "statement": permissions.STATEMENT,
                "statement_version": permissions.STATEMENT_VERSION,
                "in_use": False,
            }
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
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
    on_database = {
        "create-workspace": _create_key,
        "create-key": _create_key,
        "keys": _keys,
        "workspace": _delete_workspace,
        "retention": _retention,
        "shared-training": _shared_training,
    }
    if args.cmd in on_database:
        db = Database(settings.database_url)
        try:
            return on_database[args.cmd](db, args)
        finally:
            db.engine.dispose()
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
            # The application writes one line per request itself, without addresses.
            access_log=False,
        )
        return 0
    if args.cmd == "openapi":
        from eta_api.main import create_app

        print(json.dumps(create_app(settings).openapi(), indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

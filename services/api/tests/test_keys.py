"""Keys: what they may do, how long, when they were used, and that they are never shown again."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import pytest
from conftest import key_for, make_client
from eta_api.db import Database, utcnow
from eta_api.models import ApiKey
from sqlalchemy import select, text, update

Cli = Callable[..., int]
Capture = pytest.CaptureFixture[str]


def listed(run_cli: Cli, capsys: Capture, *args: str) -> tuple[list[dict[str, Any]], str]:
    capsys.readouterr()
    assert run_cli("keys", "list", *args) == 0
    out = capsys.readouterr()
    return json.loads(out.out), out.out + out.err


def test_life_of_a_key(db: Database, run_cli: Cli, capsys: Capture) -> None:
    assert run_cli("create-workspace", "wk") == 0
    first = json.loads(capsys.readouterr().out)
    assert first["scopes"] == ["ingest", "read"]
    made = run_cli(
        "keys", "create", "wk", "--label", "laptop", "--scopes", "admin", "--expires-days", "30"
    )
    assert made == 0
    admin = json.loads(capsys.readouterr().out)
    with make_client(db) as c:

        def status(key: dict[str, Any], path: str) -> int:
            headers = {"Authorization": f"Bearer {key['api_key']}"}
            return int(c.get(path, headers=headers).status_code)

        assert (status(first, "/v1/runs"), status(first, "/v1/export")) == (200, 403)
        assert (status(admin, "/v1/runs"), status(admin, "/v1/export")) == (403, 200)
        keys, printed = listed(run_cli, capsys, "wk")
        assert [(k["label"], k["scopes"], k["state"]) for k in keys] == [
            ("initial", ["ingest", "read"], "valid"),
            ("laptop", ["admin"], "valid"),
        ]
        expires = datetime.fromisoformat(keys[1]["expires_at"]) - utcnow()
        assert timedelta(days=29) < expires < timedelta(days=31)
        with db.sessionmaker() as s:
            hashes = list(s.scalars(select(ApiKey.key_hash)))
        for secret in (first["api_key"], admin["api_key"], *hashes, "eta_"):
            assert secret not in printed

        assert run_cli("keys", "revoke", str(keys[0]["key_id"])) == 0
        assert first["api_key"] not in "".join(capsys.readouterr())
        assert (status(first, "/v1/runs"), status(admin, "/v1/export")) == (401, 200)
        assert listed(run_cli, capsys)[0][0]["state"] == "revoked"
        with db.sessionmaker() as s:
            s.execute(update(ApiKey).values(expires_at=utcnow() - timedelta(seconds=1)))
            s.commit()
        assert status(admin, "/v1/export") == 401
        assert listed(run_cli, capsys)[0][1]["state"] == "expired"
    assert run_cli("keys", "revoke", "99999") == 1


def test_wrong_input_is_explained(db: Database, run_cli: Cli, capsys: Capture) -> None:
    key_for(db, "wk")
    assert run_cli("keys", "create", "nobody") == 1
    for args in (["--scopes", "everything"], ["--scopes", ""], ["--expires-days", "0"]):
        with pytest.raises(SystemExit):
            run_cli("keys", "create", "wk", *args)
        assert "must be" in (err := capsys.readouterr().err) or "at least one" in err


def test_last_use_is_known_to_the_hour(db: Database) -> None:
    h = key_for(db, "wk")

    def used() -> datetime | None:
        with db.sessionmaker() as s:
            return s.scalars(select(ApiKey.last_used_at)).one()

    assert used() is None
    with make_client(db) as c:
        c.get("/v1/runs", headers=h)
        at = used()
        assert at is not None and (at.minute, at.second, at.microsecond) == (0, 0, 0)
        assert timedelta(0) <= utcnow() - at < timedelta(hours=1, minutes=1)
        # Not written again within the hour.
        with db.sessionmaker() as s:
            s.execute(update(ApiKey).values(last_used_at=None))
            s.commit()
        c.get("/v1/runs", headers=h)
        assert used() is None


def test_keys_from_before_scopes_keep_working(db: Database, alembic_cfg: Any) -> None:
    """The migration in both directions, with keys in the table."""
    from alembic import command

    raw = key_for(db, "wk", "ingest read")
    narrow, limited = key_for(db, "wk", "read"), key_for(db, "wk", expires_at=utcnow())
    everything = key_for(db, "wk")
    db.engine.dispose()
    command.downgrade(alembic_cfg, "0005")
    with db.sessionmaker() as s:
        revoked = s.execute(text("SELECT revoked_at IS NULL FROM api_keys ORDER BY id")).scalars()
        # What was limited would have become more powerful, so it ended.
        assert [bool(v) for v in revoked] == [True, False, False, True]
    db.engine.dispose()
    command.upgrade(alembic_cfg, "head")
    with make_client(db) as c:
        for h in (raw, everything):
            assert c.get("/v1/session", headers=h).json()["scopes"] == ["ingest", "read"]
            assert c.get("/v1/runs", headers=h).status_code == 200
            assert c.delete("/v1/runs/x", headers=h).status_code == 403
        for h in (narrow, limited):
            assert c.get("/v1/runs", headers=h).status_code == 401


def test_permission_for_shared_training(
    db: Database, run_cli: Cli, capsys: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, other = key_for(db, "wk"), key_for(db, "wk2")
    url = "/v1/settings/shared-training"
    with make_client(db) as c:
        first = c.get(url, headers=h).json()
        assert (first["allowed"], first["decided_at"], first["in_use"]) == (False, None, False)
        # Agreeing needs the text that was read; nothing is assumed.
        for body, status in (
            ({}, 422),
            ({"allowed": True}, 409),
            ({"allowed": True, "statement_version": "0"}, 409),
            ({"allowed": True, "statement_version": first["statement_version"]}, 200),
        ):
            assert c.put(url, json=body, headers=h).status_code == status
            assert c.get(url, headers=h).json()["allowed"] is (status == 200)
        assert c.get(url, headers=other).json()["allowed"] is False
        # Another text is another question.
        with monkeypatch.context() as patch:
            patch.setattr("eta_api.permissions.STATEMENT_VERSION", "2")
            assert c.get(url, headers=h).json()["allowed"] is False
        assert c.put(url, json={"allowed": False}, headers=h).json()["allowed"] is False

    assert run_cli("shared-training", "allow", "wk") == 1  # nobody there to read it


def test_permission_command(db: Database, run_cli: Cli, capsys: Capture) -> None:
    key_for(db, "wk")
    for args, allowed in (
        (("show", "wk"), False),
        (("allow", "wk", "--yes"), True),
        (("withdraw", "wk"), False),
    ):
        capsys.readouterr()
        assert run_cli("shared-training", *args) == 0
        assert json.loads(capsys.readouterr().out)["allowed"] is allowed
    assert run_cli("shared-training", "show", "nobody") == 1

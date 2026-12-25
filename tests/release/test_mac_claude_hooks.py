"""The script that edits Claude Code's settings leaves everything that is not ours as it was.

Every test works in a temporary folder; the settings of this computer are never read.
"""

from __future__ import annotations

import importlib.util
import json
import os
import stat
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).parents[2] / "apps" / "mac" / "install" / "claude_hooks.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("eta_claude_hooks", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


claude_hooks = _load()

SYNCHRONOUS = {"SessionStart", "UserPromptSubmit", "Stop", "StopFailure", "SessionEnd"}
ASYNCHRONOUS = {"PostToolUse", "PostToolUseFailure", "PermissionRequest", "PreToolUse"}

OWN: dict[str, Any] = {
    "model": "opus",
    "env": {"SOMETHING": "kept ✓"},
    "hooks": {
        "Stop": [{"hooks": [{"type": "command", "command": "say done"}]}],
        "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "check"}]}],
        "Notification": [{"matcher": "", "hooks": []}],
    },
    "permissions": {"allow": ["Bash(ls)"], "deny": []},
    "zz": [1, 2.5, None, True, 12345678901234567890],
}


@pytest.fixture
def command(tmp_path: Path) -> str:
    helper = tmp_path / "Application Support" / "Agent ETA" / "bin" / "eta-claude-hook"
    helper.parent.mkdir(parents=True)
    helper.write_text("#!/bin/sh\n")
    helper.chmod(0o755)
    return str(helper)


@pytest.fixture
def settings(tmp_path: Path) -> Path:
    return tmp_path / ".claude" / "settings.json"


def _write(path: Path, content: object) -> bytes:
    path.parent.mkdir(exist_ok=True)
    text = (
        content
        if isinstance(content, str)
        else json.dumps(content, indent=2, ensure_ascii=False) + "\n"
    )
    path.write_text(text)
    return path.read_bytes()


def _run(action: str, settings: Path, command: str, version: str | None = "2.1.316") -> int:
    args = [action, "--settings", str(settings), "--command", command]
    if version is not None:
        args += ["--claude-version", version]
    return int(claude_hooks.main(args))


def _ours(settings: Path, command: str) -> dict[str, tuple[str | None, dict[str, Any]]]:
    found: dict[str, tuple[str | None, dict[str, Any]]] = {}
    for event, groups in json.loads(settings.read_text()).get("hooks", {}).items():
        for group in groups:
            for handler in group.get("hooks", []):
                if handler.get("command") == command:
                    assert event not in found, f"twice in {event}"
                    found[event] = (group.get("matcher"), handler)
    return found


def _backups(settings: Path) -> list[Path]:
    return sorted(settings.parent.glob("settings.json.backup-*"))


def test_a_missing_file_is_created(settings: Path, command: str) -> None:
    assert _run("install", settings, command) == 0
    ours = _ours(settings, command)
    assert set(ours) == SYNCHRONOUS | ASYNCHRONOUS | {"PostModelSwitch"}
    for event, (matcher, handler) in ours.items():
        expected: dict[str, Any] = {"type": "command", "command": command, "args": []}
        expected.update({"timeout": 5} if event in SYNCHRONOUS else {"async": True})
        assert handler == expected
        assert matcher == ("AskUserQuestion|ExitPlanMode" if event == "PreToolUse" else None)
    assert stat.S_IMODE(settings.stat().st_mode) == 0o600
    assert _backups(settings) == []


@pytest.mark.parametrize("content", ["", " \n", "{}"])
def test_an_empty_file(settings: Path, command: str, content: str) -> None:
    _write(settings, content)
    assert _run("install", settings, command) == 0
    assert "UserPromptSubmit" in _ours(settings, command)


def test_own_hooks_on_the_same_event_are_kept(settings: Path, command: str) -> None:
    _write(settings, OWN)
    assert _run("install", settings, command) == 0
    after = json.loads(settings.read_text())
    for event, groups in OWN["hooks"].items():
        assert after["hooks"][event][: len(groups)] == groups
    assert len(after["hooks"]["Stop"]) == 2


def test_unknown_keys_and_key_order_are_kept(settings: Path, command: str) -> None:
    before = _write(settings, OWN)
    assert _run("install", settings, command) == 0
    after = json.loads(settings.read_text())
    assert list(after) == list(OWN)
    assert list(after["hooks"])[:3] == list(OWN["hooks"])
    assert {k: v for k, v in after.items() if k != "hooks"} == {
        k: v for k, v in OWN.items() if k != "hooks"
    }
    assert "kept ✓" in settings.read_text()
    (backup,) = _backups(settings)
    assert backup.read_bytes() == before


@pytest.mark.parametrize(
    "content",
    [
        '{"model": "opus",}',
        '{\n  // mine\n  "model": "opus"\n}',
        '{"hooks": {}, "hooks": {}}',
        '{"a": NaN}',
        "[]",
        '"text"',
        '{"hooks": []}',
        '{"hooks": {"Stop": {}}}',
    ],
)
@pytest.mark.parametrize("action", ["install", "uninstall"])
def test_a_file_that_is_not_understood_is_left_alone(
    settings: Path, command: str, content: str, action: str, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _write(settings, content)
    assert _run(action, settings, command) == 1
    assert settings.read_bytes() == before
    assert sorted(settings.parent.iterdir()) == [settings]
    assert "not changed" in capsys.readouterr().err


def test_a_file_that_is_not_text_is_left_alone(settings: Path, command: str) -> None:
    settings.parent.mkdir()
    settings.write_bytes(b'{"a": "\xff"}')
    assert _run("install", settings, command) == 1
    assert settings.read_bytes() == b'{"a": "\xff"}'


def test_installing_twice_equals_once(settings: Path, command: str) -> None:
    _write(settings, OWN)
    _run("install", settings, command)
    once = settings.read_bytes()
    assert _run("install", settings, command) == 0
    assert settings.read_bytes() == once
    assert len(_backups(settings)) == 1


@pytest.mark.parametrize("original", [OWN, {"model": "opus"}, {"hooks": {"Stop": []}}])
def test_install_then_uninstall_equals_the_original(
    settings: Path, command: str, original: dict[str, Any]
) -> None:
    before = _write(settings, original)
    _run("install", settings, command)
    assert _run("uninstall", settings, command) == 0
    after = json.loads(settings.read_text())
    if original == {"hooks": {"Stop": []}}:
        # An empty list of one's own cannot be told from one that we emptied.
        assert after == {}
    else:
        assert settings.read_bytes() == before


def test_uninstall_takes_only_our_entries(settings: Path, command: str) -> None:
    mixed = {
        "hooks": {
            "Stop": [
                {
                    "hooks": [
                        {"type": "command", "command": command, "args": []},
                        {"type": "command", "command": "say done"},
                    ]
                }
            ]
        }
    }
    _write(settings, mixed)
    assert _run("uninstall", settings, command) == 0
    assert json.loads(settings.read_text()) == {
        "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "say done"}]}]}
    }


@pytest.mark.parametrize("content", [None, OWN])
def test_uninstall_without_our_entries_changes_nothing(
    settings: Path, command: str, content: dict[str, Any] | None
) -> None:
    before = None if content is None else _write(settings, content)
    assert _run("uninstall", settings, command) == 0
    assert (settings.read_bytes() if settings.exists() else None) == before
    assert not settings.parent.exists() or _backups(settings) == []


@pytest.mark.parametrize(
    ("version", "switch", "interrupt"),
    [
        ("2.1.250", False, False),
        ("2.1.251", True, False),
        ("2.1.316", True, False),
        ("2.1.335", True, True),
        ("2.2.0", True, True),
        ("unknown", False, False),
    ],
)
def test_events_a_version_does_not_know_are_left_out(
    settings: Path, command: str, version: str, switch: bool, interrupt: bool
) -> None:
    assert _run("install", settings, command, version) == 0
    ours = _ours(settings, command)
    assert ("PostModelSwitch" in ours, "Interrupt" in ours) == (switch, interrupt)
    if interrupt:
        assert ours["Interrupt"][1]["timeout"] == 5
        assert "async" not in ours["Interrupt"][1]
    if switch:
        assert ours["PostModelSwitch"][1]["async"] is True


def test_a_newer_claude_code_adds_what_is_new_once(settings: Path, command: str) -> None:
    _write(settings, OWN)
    _run("install", settings, command, "2.1.316")
    assert _run("install", settings, command, "2.1.335") == 0
    assert "Interrupt" in _ours(settings, command)
    assert len(json.loads(settings.read_text())["hooks"]["Stop"]) == 2
    assert _run("install", settings, command, "2.1.316") == 0
    assert "Interrupt" not in json.loads(settings.read_text())["hooks"]


def test_show_prints_what_install_adds_and_writes_nothing(
    settings: Path, command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run("show", settings, command) == 0
    shown = json.loads(capsys.readouterr().out)
    assert not settings.parent.exists()
    _run("install", settings, command)
    assert json.loads(settings.read_text()) == shown
    assert json.loads(capsys.readouterr().out) == shown


def test_a_link_and_the_mode_are_kept(tmp_path: Path, settings: Path, command: str) -> None:
    target = tmp_path / "dotfiles" / "claude.json"
    _write(target, OWN)
    target.chmod(0o640)
    settings.parent.mkdir()
    settings.symlink_to(target)
    assert _run("install", settings, command) == 0
    assert settings.is_symlink() and os.readlink(settings) == str(target)
    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    assert "UserPromptSubmit" in _ours(target, command)
    (backup,) = _backups(settings)
    assert stat.S_IMODE(backup.stat().st_mode) == 0o640
    assert [p.name for p in target.parent.iterdir()] == ["claude.json"]


def test_the_indentation_stays(settings: Path, command: str) -> None:
    _write(settings, '{\n\t"model": "opus"\n}')
    _run("install", settings, command)
    text = settings.read_text()
    assert '\n\t"model"' in text and not text.endswith("\n")


def test_a_change_made_meanwhile_is_not_overwritten(
    settings: Path, command: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(settings, OWN)
    backup = claude_hooks._backup

    def meanwhile(*args: Any) -> Any:
        settings.write_text('{"model": "changed meanwhile"}')
        return backup(*args)

    monkeypatch.setattr(claude_hooks, "_backup", meanwhile)
    assert _run("install", settings, command) == 1
    assert settings.read_text() == '{"model": "changed meanwhile"}'


def test_install_needs_the_helper(settings: Path, tmp_path: Path) -> None:
    assert _run("install", settings, str(tmp_path / "missing")) == 1
    assert not settings.exists()


def _claude(folder: Path, version: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "claude").write_text(f"#!/bin/sh\necho '{version} (Claude Code)'\n")
    (folder / "claude").chmod(0o755)


@pytest.mark.parametrize(
    ("installed", "desktop", "interrupt", "switch"),
    [
        (["2.1.340"], [], True, True),
        (["2.1.340", "2.1.316"], [], False, True),
        (["2.1.340"], ["2.1.200", "predownload-version"], False, False),
        ([], ["2.1.358"], True, True),
        ([], [], False, False),
        (["2.1.340", "something else"], [], False, False),
    ],
)
def test_the_oldest_claude_code_on_the_computer_counts(
    settings: Path,
    command: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    installed: list[str],
    desktop: list[str],
    interrupt: bool,
    switch: bool,
) -> None:
    home = tmp_path / "home"
    places = [tmp_path / "first", home / ".local" / "bin"]
    for place, version in zip(places, installed, strict=False):
        _claude(place, version)
    bundled = home / "Library" / "Application Support" / "Claude" / "claude-code"
    for name in desktop:
        (bundled / name).mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", str(tmp_path / "first"))
    assert _run("install", settings, command, version=None) == 0
    ours = _ours(settings, command)
    assert ("PostModelSwitch" in ours, "Interrupt" in ours) == (switch, interrupt)

#!/usr/bin/env python3
"""Add the Agent ETA hooks to Claude Code's settings, or take them out again.

    claude_hooks.py show|install|uninstall --settings PATH --command PATH [--claude-version X.Y.Z]

Everything else in the file stays. A file that cannot be understood is not touched. Before a
change, a dated copy is written next to the file. Only the Python standard library is used.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

#: Claude Code waits for these: it may exit right after them.
WAITED_FOR = ("SessionStart", "UserPromptSubmit", "Stop", "StopFailure", "SessionEnd", "Interrupt")
#: These run in the background, so that no tool call waits for the helper.
BACKGROUND = (
    "PostToolUse",
    "PostToolUseFailure",
    "PermissionRequest",
    "PreToolUse",
    "PostModelSwitch",
)
MATCHERS = {"PreToolUse": "AskUserQuestion|ExitPlanMode"}
#: Events an older Claude Code does not know, and may warn about at every start.
#: https://code.claude.com/docs/en/hooks.md
SINCE = {"PostModelSwitch": (2, 1, 251), "Interrupt": (2, 1, 335)}


class Refused(Exception):
    """Nothing was changed."""


def _version(text: str) -> tuple[int, int, int] | None:
    found = re.search(r"(\d+)\.(\d+)\.(\d+)", text)
    return None if found is None else (int(found[1]), int(found[2]), int(found[3]))


def oldest_claude_code() -> tuple[int, int, int] | None:
    """The oldest Claude Code on this computer: all of them read the same settings. None if
    there is none, or one does not say what it is."""
    home = Path.home()
    places = [Path(folder) for folder in os.environ.get("PATH", "").split(os.pathsep) if folder]
    places += [home / ".local" / "bin", home / ".claude" / "local"]
    versions: list[tuple[int, int, int]] = []
    for program in {os.path.realpath(place / "claude") for place in places}:
        if not os.path.isfile(program) or not os.access(program, os.X_OK):
            continue
        try:
            said = subprocess.run(
                [program, "--version"], capture_output=True, text=True, timeout=20, check=True
            ).stdout
        except (OSError, subprocess.SubprocessError, UnicodeError):
            return None
        version = _version(said)
        if version is None:
            return None
        versions.append(version)
    # The desktop app brings its own, in folders named after the version.
    bundled = home / "Library" / "Application Support" / "Claude" / "claude-code"
    if bundled.is_dir():
        for folder in bundled.iterdir():
            if re.fullmatch(r"\d+\.\d+\.\d+", folder.name) and (version := _version(folder.name)):
                versions.append(version)
    return min(versions, default=None)


def entries(command: str, version: tuple[int, int, int] | None) -> dict[str, dict[str, Any]]:
    """One group of hooks for each event, ours alone."""
    groups: dict[str, dict[str, Any]] = {}
    for event in WAITED_FOR + BACKGROUND:
        since = SINCE.get(event)
        if since is not None and (version is None or version < since):
            continue
        # With "args", Claude Code starts the program itself, without a shell.
        handler: dict[str, Any] = {"type": "command", "command": command, "args": []}
        if event in BACKGROUND:
            handler["async"] = True
        else:
            handler["timeout"] = 5
        matcher = {"matcher": MATCHERS[event]} if event in MATCHERS else {}
        groups[event] = {**matcher, "hooks": [handler]}
    return groups


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("the same key appears twice, so rewriting it would lose one")
    return found


def _no_constant(name: str) -> None:
    raise ValueError(f"{name} is not JSON")


def parse(content: bytes) -> dict[str, Any]:
    try:
        text = content.decode("utf-8-sig")
        if not text.strip():
            return {}
        settings = json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_no_constant)
    except (ValueError, RecursionError) as error:
        raise Refused(f"it is not valid JSON ({error})") from None
    if not isinstance(settings, dict):
        raise Refused("it is not a JSON object")
    hooks = settings.get("hooks", {})
    if not isinstance(hooks, dict) or not all(isinstance(g, list) for g in hooks.values()):
        raise Refused('"hooks" is not an object of lists')
    return settings


def _is_ours(handler: object, command: str) -> bool:
    return isinstance(handler, dict) and handler.get("command") == command


def installed(settings: dict[str, Any], command: str) -> list[str]:
    """Our entries, each as text, to compare with what should be there."""
    found = []
    for event, groups in settings.get("hooks", {}).items():
        for group in groups:
            handlers = group.get("hooks") if isinstance(group, dict) else None
            for handler in handlers if isinstance(handlers, list) else []:
                if _is_ours(handler, command):
                    found.append(json.dumps([event, group.get("matcher"), handler], sort_keys=True))
    return sorted(found)


def changed(
    settings: dict[str, Any], command: str, add: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    """The settings with our entries replaced by `add`. A group or event that held nothing but
    ours goes with them; everything else stays where it was."""
    result: dict[str, Any] = json.loads(json.dumps(settings))
    hooks: dict[str, list[Any]] = result.get("hooks", {})
    emptied = set()
    for event, groups in hooks.items():
        kept = []
        for group in groups:
            handlers = group.get("hooks") if isinstance(group, dict) else None
            if isinstance(handlers, list) and any(_is_ours(h, command) for h in handlers):
                others = [h for h in handlers if not _is_ours(h, command)]
                emptied.add(event)
                if not others:
                    continue
                group["hooks"] = others
            kept.append(group)
        hooks[event] = kept
    for event, group in add.items():
        hooks.setdefault(event, []).append(group)
    for event in emptied:
        if not hooks[event]:
            del hooks[event]
    if add:
        result["hooks"] = hooks
    elif emptied and not hooks:
        result.pop("hooks", None)
    return result


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _text(settings: dict[str, Any], before: bytes | None) -> bytes:
    """Written as the file was: the same indentation and last line."""
    indent: int | str = 2
    if before and (found := re.search(rb'\n([ \t]+)"', before)):
        indent = found[1].decode()
    last = "\n" if before is None or not before.strip() or before.endswith(b"\n") else ""
    try:
        return (json.dumps(settings, indent=indent, ensure_ascii=False) + last).encode()
    except UnicodeEncodeError:
        return (json.dumps(settings, indent=indent) + last).encode()


def _backup(path: Path, content: bytes, mode: int) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    number = 1
    while True:
        suffix = "" if number == 1 else f"-{number}"
        backup = path.with_name(f"{path.name}.backup-{stamp}{suffix}")
        try:
            descriptor = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        except FileExistsError:
            number += 1
            continue
        with os.fdopen(descriptor, "wb") as file:
            os.fchmod(file.fileno(), mode)
            file.write(content)
        return backup


def write(path: Path, before: bytes | None, settings: dict[str, Any]) -> Path | None:
    """Replace the file in one step, through a link if it is one. Returns the backup."""
    target = Path(os.path.realpath(path))
    target.parent.mkdir(parents=True, exist_ok=True)
    mode = 0o600 if before is None else target.stat().st_mode & 0o777
    descriptor, temporary = tempfile.mkstemp(prefix=".settings-", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as file:
            os.fchmod(file.fileno(), mode)
            file.write(_text(settings, before))
            file.flush()
            os.fsync(file.fileno())
        backup = None if before is None else _backup(path, before, mode)
        if _read(path) != before:
            raise Refused("it changed while this ran; run the command again")
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return backup


def _say(words: str) -> None:
    print(words, file=sys.stderr)


def run(action: str, path: Path, command: str, version: tuple[int, int, int] | None) -> None:
    add = {} if action == "uninstall" else entries(command, version)
    if action != "uninstall":
        print(json.dumps({"hooks": {e: [g] for e, g in add.items()}}, indent=2, ensure_ascii=False))
        left_out = [event for event in SINCE if event not in add]
        if left_out:
            found = "unknown" if version is None else ".".join(map(str, version))
            _say(f"Left out for this Claude Code ({found}): {', '.join(sorted(left_out))}.")
    if action == "show":
        _say(f"Nothing was changed. `install` adds these lines to {path}.")
        return
    if action == "install" and not (os.path.isfile(command) and os.access(command, os.X_OK)):
        raise Refused(f"there is no program at {command}; install Agent ETA first")

    before = _read(path)
    settings = parse(before or b"")
    if action == "install" and settings.get("disableAllHooks"):
        _say('Note: "disableAllHooks" is set in this file, so Claude Code runs no hooks.')
    wanted = installed({"hooks": {e: [g] for e, g in add.items()}}, command)
    if installed(settings, command) == wanted:
        _say("Nothing to do: the hooks are already " + ("there." if wanted else "gone."))
        return
    backup = write(path, before, changed(settings, command, add))
    _say(f"{'Added to' if add else 'Removed from'} {path}.")
    if backup is not None:
        _say(f"The file as it was: {backup}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0] if __doc__ else None)
    parser.add_argument("action", choices=["show", "install", "uninstall"])
    parser.add_argument("--settings", type=Path, required=True)
    parser.add_argument("--command", required=True, help="the eta-claude-hook program")
    parser.add_argument("--claude-version", help="X.Y.Z or unknown; default: the oldest found")
    args = parser.parse_args(argv)
    version = None
    if args.claude_version is None:
        if args.action != "uninstall":
            version = oldest_claude_code()
    elif args.claude_version != "unknown":
        version = _version(args.claude_version)
        if version is None:
            parser.error("--claude-version must be X.Y.Z or unknown")
    command = os.path.abspath(args.command)
    try:
        run(args.action, args.settings, command, version)
    except (Refused, OSError) as error:
        _say(f"{args.settings} was not changed: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

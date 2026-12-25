"""install.sh and uninstall.sh, run for real below a temporary folder.

Nothing of this computer's is touched: everything goes below `--prefix`, which also keeps
launchctl out of it (a stand-in on the PATH checks that). The app and the dashboard are
stand-ins; the server is the real one, installed from uv.lock.
"""

from __future__ import annotations

import json
import os
import plistlib
import shutil
import signal
import socket
import stat
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).parents[2]
INSTALL = ROOT / "apps" / "mac" / "install"

pytestmark = pytest.mark.skipif(
    sys.platform != "darwin" or not all(map(shutil.which, ["swift", "uv", "node", "plutil"])),
    reason="the Mac installer needs macOS, Swift, uv and Node",
)

#: What apps/mac/bundle/build.sh makes, as far as the installer cares.
BUILD_STUB = """#!/bin/sh
set -eu
app="$1/Agent ETA.app/Contents"
mkdir -p "$app/MacOS" "$app/Helpers"
printf '#!/bin/sh\\nexit 0\\n' >"$app/MacOS/EtaPill"
printf '#!/bin/sh\\necho %s\\n' "${STUB_VERSION:-one}" >"$app/Helpers/eta-claude-hook"
chmod 755 "$app/MacOS/EtaPill" "$app/Helpers/eta-claude-hook"
plutil -create xml1 "$app/Info.plist"
plutil -insert CFBundleExecutable -string EtaPill "$app/Info.plist"
"""


@dataclass
class Installation:
    prefix: Path
    environment: dict[str, str]
    launchctl_calls: Path

    @property
    def support(self) -> Path:
        return self.prefix / "Library" / "Application Support" / "Agent ETA"

    @property
    def app(self) -> Path:
        return self.prefix / "Applications" / "Agent ETA.app"

    def agent(self, name: str) -> Path:
        return self.prefix / "Library" / "LaunchAgents" / f"dev.agent-eta.{name}.plist"

    def run(self, script: str, *args: str, **environment: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["/bin/sh", str(INSTALL / script), "--prefix", str(self.prefix), *args],
            env=self.environment | environment,
            capture_output=True,
            text=True,
            timeout=600,
        )

    def version(self) -> Path:
        return (self.support / "server" / "current").resolve()


def _installation(folder: Path) -> Installation:
    build = folder / "build.sh"
    build.write_text(BUILD_STUB)
    build.chmod(0o755)
    dashboard = folder / "dist"
    dashboard.mkdir()
    (dashboard / "index.html").write_text("<!doctype html><title>stand-in dashboard</title>")
    tools = folder / "tools"
    tools.mkdir()
    calls = folder / "launchctl.calls"
    (tools / "launchctl").write_text(f'#!/bin/sh\necho "$@" >>"{calls}"\n')
    (tools / "launchctl").chmod(0o755)
    environment = {k: v for k, v in os.environ.items() if not k.startswith(("ETA_", "VIRTUAL"))}
    environment |= {
        "PATH": f"{tools}{os.pathsep}{environment['PATH']}",
        "ETA_BUILD_SCRIPT": str(build),
        "ETA_DASHBOARD_DIST": str(dashboard),
    }
    return Installation(folder / "a prefix & <more>", environment, calls)


@pytest.fixture(scope="module")
def installed(tmp_path_factory: pytest.TempPathFactory) -> Installation:
    installation = _installation(tmp_path_factory.mktemp("mac-install"))
    done = installation.run("install.sh", "--no-launch")
    assert done.returncode == 0, done.stdout + done.stderr
    return installation


def _free_port() -> int:
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        return int(server.getsockname()[1])


@contextmanager
def _server(installation: Installation) -> Iterator[str]:
    """The installed server, started as launchd would, on a free port."""
    port = _free_port()
    program = json.loads(
        subprocess.check_output(
            ["plutil", "-convert", "json", "-o", "-", str(installation.agent("server"))]
        )
    )["ProgramArguments"]
    environment = {"PATH": "/usr/bin:/bin", "ETA_PORT": str(port)}
    process = subprocess.Popen(program, env=environment, start_new_session=True, cwd="/")
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(150):
            try:
                urllib.request.urlopen(f"{url}/healthz", timeout=1)
                break
            except OSError:
                assert process.poll() is None, _log(installation)
                time.sleep(0.2)
        yield url
    finally:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=20)


def _log(installation: Installation) -> str:
    return (installation.support / "logs" / "server.log").read_text()


def _get(url: str, body: Any = None) -> str:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as answer:
        return str(answer.read().decode())


def test_the_app_the_helper_and_the_login_items_are_in_place(installed: Installation) -> None:
    helper = installed.support / "bin" / "eta-claude-hook"
    assert helper.read_bytes() == (installed.app / "Contents/Helpers/eta-claude-hook").read_bytes()
    assert os.access(helper, os.X_OK)
    for name in ("server", "pill"):
        subprocess.run(["plutil", "-lint", str(installed.agent(name))], check=True)
    pill = installed.agent("pill").read_text()
    assert "Agent ETA.app/Contents/MacOS/EtaPill" in pill.replace("&amp;", "&")
    assert not installed.launchctl_calls.exists()


def test_the_login_items_start_exactly_these_programs(installed: Installation) -> None:
    def program(name: str) -> object:
        return plistlib.loads(installed.agent(name).read_bytes())["ProgramArguments"]

    assert program("server") == ["/bin/sh", str(installed.support / "server.sh")]
    executables = list((installed.app / "Contents" / "MacOS").iterdir())
    assert program("pill") == [str(executables[0])]


def test_what_is_in_the_support_folder_is_private(installed: Installation) -> None:
    for folder in ("", "bin", "data", "logs", "server"):
        assert stat.S_IMODE((installed.support / folder).stat().st_mode) == 0o700, folder
    assert stat.S_IMODE((installed.support / "data" / "eta.db").stat().st_mode) == 0o600


def test_nothing_installed_points_into_the_checkout(installed: Installation) -> None:
    """The checkout is below the Desktop, which macOS guards, and may move."""
    needles = {str(ROOT).encode(), str(ROOT.resolve()).encode()}
    found = []
    for folder, folders, files in os.walk(installed.prefix):
        for name in folders + files:
            path = Path(folder) / name
            if path.is_symlink():
                content = os.fsencode(os.readlink(path))
            elif path.is_file():
                content = path.read_bytes()
            else:
                continue
            if any(needle in content for needle in needles):
                found.append(str(path.relative_to(installed.prefix)))
    assert found == []


def test_the_installed_server_answers_and_keeps_its_data(installed: Installation) -> None:
    event = {
        "schema_version": "1.0",
        "event_id": "kept-1",
        "run_id": "kept",
        "task_id": "kept.1",
        "source_type": "manual",
        "event_type": "task_started",
        "occurred_at": "2026-05-28T20:00:00Z",
        "observed_at": "2026-05-28T20:00:00Z",
    }
    with _server(installed) as url:
        assert "stand-in dashboard" in _get(f"{url}/dashboard/")
        assert json.loads(_get(f"{url}/v1/events", {"events": [event]}))["accepted"] == 1
    first = installed.version()

    done = installed.run("install.sh", "--no-launch", STUB_VERSION="two")
    assert done.returncode == 0, done.stdout + done.stderr
    assert installed.version() != first
    helper = installed.support / "bin" / "eta-claude-hook"
    assert "two" in helper.read_text()
    with _server(installed) as url:
        assert "kept.1" in _get(f"{url}/v1/tasks?limit=5")
    # The version before this one is kept for going back; nothing older is.
    assert installed.run("install.sh", "--no-launch").returncode == 0
    versions = [p for p in (installed.support / "server").iterdir() if not p.is_symlink()]
    assert len(versions) == 2 and first not in versions
    assert not installed.launchctl_calls.exists()


def test_a_failed_update_leaves_the_old_version(installed: Installation, tmp_path: Path) -> None:
    helper = installed.support / "bin" / "eta-claude-hook"
    before = (installed.version(), helper.read_bytes(), installed.agent("pill").read_bytes())
    versions = sorted((installed.support / "server").iterdir())
    broken = tmp_path / "broken.sh"
    broken.write_text("#!/bin/sh\nexit 1\n")
    broken.chmod(0o755)
    for failing in ({"ETA_BUILD_SCRIPT": str(broken)}, {"ETA_DASHBOARD_DIST": str(tmp_path)}):
        done = installed.run("install.sh", "--no-launch", **failing)
        assert done.returncode != 0
        assert (installed.version(), helper.read_bytes(), installed.agent("pill").read_bytes()) == (
            before
        )
        assert sorted((installed.support / "server").iterdir()) == versions
        assert installed.app.is_dir()


def test_uninstall_leaves_only_the_data(tmp_path: Path, installed: Installation) -> None:
    # A copy, so that the other tests do not depend on the order.
    copy = _installation(tmp_path)
    shutil.copytree(installed.prefix, copy.prefix, symlinks=True)
    settings = copy.prefix / ".claude" / "settings.json"
    settings.parent.mkdir()
    ours = {"type": "command", "command": str(copy.support / "bin" / "eta-claude-hook")}
    theirs = {"type": "command", "command": "say done"}
    settings.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [ours, theirs]}]}}))

    done = copy.run("uninstall.sh")
    assert done.returncode == 0, done.stdout + done.stderr
    assert str(copy.support / "data") in done.stdout
    assert json.loads(settings.read_text()) == {"hooks": {"Stop": [{"hooks": [theirs]}]}}
    assert not copy.app.exists()
    assert not copy.agent("server").exists() and not copy.agent("pill").exists()
    # The mark says the folder is the installer's, for a later --delete-data.
    assert sorted(p.name for p in copy.support.iterdir()) == [".agent-eta", "data"]
    assert (copy.support / "data" / "eta.db").is_file()

    assert copy.run("uninstall.sh", "--delete-data").returncode == 0
    assert not copy.support.exists()
    assert not copy.launchctl_calls.exists()


def test_uninstall_stops_if_the_settings_cannot_be_cleaned(
    tmp_path: Path, installed: Installation
) -> None:
    """Without the helper, hooks that stay would fail at every prompt."""
    copy = _installation(tmp_path)
    shutil.copytree(installed.prefix, copy.prefix, symlinks=True)
    settings = copy.prefix / ".claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text("{ not JSON")
    assert copy.run("uninstall.sh").returncode != 0
    assert settings.read_text() == "{ not JSON"
    assert copy.app.is_dir() and (copy.support / "bin" / "eta-claude-hook").is_file()


def test_delete_data_removes_only_what_the_installer_made(tmp_path: Path) -> None:
    installation = _installation(tmp_path)
    folder = tmp_path / "somebody's folder"
    (folder / "data").mkdir(parents=True)
    (folder / "data" / "letters.txt").write_text("keep")
    done = installation.run("uninstall.sh", "--delete-data", ETA_SUPPORT_DIR=str(folder))
    assert done.returncode == 0, done.stdout + done.stderr
    assert (folder / "data" / "letters.txt").read_text() == "keep"


@pytest.mark.parametrize(
    ("support", "reason"),
    [
        ("/", "full path"),
        ("relative/folder", "full path"),
        ("/tmp", "full path"),
        ("{home}", "home folder"),
        ("{home}/", "home folder"),
    ],
)
@pytest.mark.parametrize("script", ["install.sh", "uninstall.sh"])
def test_a_support_folder_that_is_not_its_own_is_refused(
    tmp_path: Path, script: str, support: str, reason: str
) -> None:
    """Things are removed below it: a slip in ETA_SUPPORT_DIR must not reach further."""
    installation = _installation(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    done = installation.run(script, HOME=str(home), ETA_SUPPORT_DIR=support.format(home=home))
    assert done.returncode != 0 and reason in done.stderr, done.stderr
    assert list(home.iterdir()) == [] and not installation.prefix.exists()


@pytest.mark.parametrize("prefix", ["", "/"])
def test_the_root_is_not_a_prefix(tmp_path: Path, prefix: str) -> None:
    installation = _installation(tmp_path)
    done = subprocess.run(
        ["/bin/sh", str(INSTALL / "uninstall.sh"), "--prefix", prefix],
        env=installation.environment | {"HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode != 0 and ("not the root" if prefix else "needs a folder") in done.stderr


def _without_prefix(
    folder: Path,
) -> tuple[Installation, Callable[..., subprocess.CompletedProcess[str]]]:
    """An installation as the owner's would be, in a temporary home folder. Everything that
    would reach the computer (launchctl, curl, pkill, defaults) is a stand-in on the PATH."""
    installation = _installation(folder)
    tools = folder / "tools"
    for name, script in {
        "curl": 'test ! -e "$FAKE_SERVER_DOWN"',
        "sleep": "exit 0",
        "pkill": "exit 1",
        "defaults": "exit 0",
    }.items():
        (tools / name).write_text(f"#!/bin/sh\n{script}\n")
        (tools / name).chmod(0o755)
    uv = {
        "UV_CACHE_DIR": subprocess.check_output(["uv", "cache", "dir"], text=True).strip(),
        "UV_PYTHON_INSTALL_DIR": subprocess.check_output(
            ["uv", "python", "dir"], text=True
        ).strip(),
    }
    environment = {k: v for k, v in installation.environment.items() if k != "CLAUDE_SETTINGS"}
    environment |= uv | {
        "HOME": str(installation.prefix),
        "FAKE_SERVER_DOWN": str(folder / "server-down"),
    }
    installation.prefix.mkdir()

    def run(script: str, *args: str, **more: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["/bin/sh", str(INSTALL / script), *args],
            env=environment | more,
            capture_output=True,
            text=True,
            timeout=600,
        )

    return installation, run


def test_login_items_are_started_and_a_server_that_fails_is_rolled_back(tmp_path: Path) -> None:
    installation, run = _without_prefix(tmp_path)
    calls = installation.launchctl_calls

    done = run("install.sh")
    assert done.returncode == 0, done.stdout + done.stderr
    user = f"gui/{os.getuid()}"
    server, pill = str(installation.agent("server")), str(installation.agent("pill"))
    assert calls.read_text().splitlines() == [
        f"bootout {user}/dev.agent-eta.server",
        f"bootstrap {user} {server}",
        f"bootout {user}/dev.agent-eta.pill",
        f"bootstrap {user} {pill}",
    ]
    helper = installation.support / "bin" / "eta-claude-hook"
    before = (installation.version(), helper.read_bytes())

    (tmp_path / "server-down").touch()
    calls.unlink()
    done = run("install.sh", STUB_VERSION="two")
    assert done.returncode != 0 and "the old one is back" in done.stderr, done.stderr
    assert (installation.version(), helper.read_bytes()) == before
    versions = [p for p in (installation.support / "server").iterdir() if not p.is_symlink()]
    assert versions == [before[0]]
    assert "two" not in (installation.app / "Contents/Helpers/eta-claude-hook").read_text()
    assert not Path(f"{installation.app}.old").exists()
    # The new one was started, then the old one again; the pill was left running.
    assert [line.split()[0] for line in calls.read_text().splitlines()] == [
        "bootout",
        "bootstrap",
        "bootout",
        "bootstrap",
    ]

    calls.unlink()
    done = run("uninstall.sh")
    assert done.returncode == 0, done.stdout + done.stderr
    assert calls.read_text().splitlines() == [
        f"bootout {user}/dev.agent-eta.pill",
        f"bootout {user}/dev.agent-eta.server",
    ]

"""A real ``eta-api`` process on a scratch database, for the examples and the developer guide.

Not a ``conftest.py``: the API tests import theirs by that name, and a second one hides it.
Test modules that need the ``eta_server`` fixture list this module in ``pytest_plugins``.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest


@dataclass(frozen=True)
class Server:
    url: str
    api_key: str
    #: For programs started by a test: the same imports as the test itself.
    env: dict[str, str]


@pytest.fixture(scope="session")
def eta_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    folder: Path = tmp_path_factory.mktemp("eta")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ETA_", "OPENAI_"))}
    env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p)
    server_env = env | {
        "ETA_DATABASE_URL": f"sqlite:///{folder / 'eta.db'}",
        "ETA_AUTH_MODE": "api_key",
    }

    def api(*args: str) -> str:
        command = [sys.executable, "-m", "eta_api.cli", *args]
        done = subprocess.run(command, env=server_env, cwd=folder, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout

    api("migrate")
    api("create-workspace", "wk_examples")
    key = json.loads(api("create-key", "wk_examples").splitlines()[-1])["api_key"]
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    log = folder / "serve.log"
    with log.open("w") as out:
        process = subprocess.Popen(
            [sys.executable, "-m", "eta_api.cli", "serve", "--port", str(port)],
            env=server_env,
            cwd=folder,
            stdout=out,
            stderr=subprocess.STDOUT,
        )
        try:
            wait_until_ready(url, process, log)
            yield Server(url, key, env | {"ETA_URL": url, "ETA_API_KEY": key})
        finally:
            process.terminate()
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                process.kill()


def wait_until_ready(url: str, process: subprocess.Popen[bytes], log: Path) -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline and process.poll() is None:
        try:
            with urllib.request.urlopen(url + "/readyz", timeout=2):
                return
        except OSError:
            time.sleep(0.2)
    raise AssertionError(f"eta-api did not start:\n{log.read_text()}")

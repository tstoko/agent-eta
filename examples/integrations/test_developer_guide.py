"""The Python blocks of the developer guide, run in order against a live server."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from eta_example_support import read

pytest_plugins = ("eta_live_server",)
if TYPE_CHECKING:
    from eta_live_server import Server

GUIDE = Path(__file__).parents[2] / "docs" / "developer-guide.md"
BLOCK = re.compile(r"^```(\w*)\n(.*?)^```$", re.MULTILINE | re.DOTALL)


def blocks(language: str) -> list[str]:
    return [body for found, body in BLOCK.findall(GUIDE.read_text()) if found == language]


def test_every_python_block_runs_and_records_what_the_guide_says(
    eta_server: Server, tmp_path: Path
) -> None:
    python = blocks("python")
    assert len(python) == 6
    program = tmp_path / "guide.py"
    program.write_text("\n".join(python))
    done = subprocess.run(
        [sys.executable, str(program)],
        env=eta_server.env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "p50 seconds left:" in done.stdout, done.stdout
    assert "research completed" in done.stdout and "review completed" in done.stdout

    # The commands shown for the file the guide's own block wrote.
    for command in blocks("bash"):
        if not command.startswith("eta-otel "):
            continue
        args = command.split()[1:]
        args[args.index("--url") + 1] = eta_server.url
        sent = subprocess.run(
            [sys.executable, "-m", "eta_otel.cli", *args],
            env=eta_server.env,
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert sent.returncode == 0, sent.stdout + sent.stderr

    runs = read(eta_server.url, eta_server.api_key, "/v1/runs?limit=100")["items"]
    prefixes = {run["run_id"].split("-")[0] for run in runs}
    assert {"otel", "oai"} <= prefixes

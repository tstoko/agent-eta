"""`docs/licences.md` lists what the lock files say is shipped."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).parents[2]


def _load() -> ModuleType:
    path = ROOT / "infra" / "release" / "licences.py"
    spec = importlib.util.spec_from_file_location("eta_licences", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


generator = _load()


def test_the_inventory_matches_the_lock_files() -> None:
    document = (ROOT / "docs" / "licences.md").read_text()
    assert generator.generated_block(document) == generator.render(ROOT), (
        "the dependencies changed: run `make licences`, and check the new licences"
    )


def test_the_server_lists_its_database_driver_and_bundles_list_react() -> None:
    server = generator.locked_requirements(ROOT, ["--all-packages"])
    assert "psycopg" in server and "pytest" not in server
    assert generator.python_licence("psycopg").startswith("LGPL-3.0")
    for workspace in ("apps/extension", "apps/dashboard"):
        bundled = generator.bundled_packages(ROOT, workspace)
        assert {"react", "react-dom", "scheduler", "rolldown"} <= set(bundled)
        assert "typescript" not in bundled

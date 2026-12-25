"""The project is Apache-2.0: the text, the notice, the metadata and the dependencies agree."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import tomllib
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).parents[2]

#: Of https://www.apache.org/licenses/LICENSE-2.0.txt, 11,358 bytes, unmodified.
APACHE_2 = "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"

#: Installed by users on their own, so that their packages carry the texts themselves.
PUBLISHABLE = ("packages/py_sdk", "packages/otel_mapper")


def _load() -> ModuleType:
    path = ROOT / "infra" / "release" / "licences.py"
    spec = importlib.util.spec_from_file_location("eta_licensing", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


generator = _load()


def _tracked(pattern: str) -> list[Path]:
    command = ["git", "ls-files", "--cached", "--others", "--exclude-standard", "--", pattern]
    out = subprocess.run(command, cwd=ROOT, check=True, capture_output=True, text=True).stdout
    return [ROOT / name for name in out.splitlines()]


def test_the_licence_is_the_official_text() -> None:
    assert hashlib.sha256((ROOT / "LICENSE").read_bytes()).hexdigest() == APACHE_2


def test_the_notice_names_no_person_and_points_to_what_is_not_covered() -> None:
    notice = (ROOT / "NOTICE").read_text()
    assert "Copyright 2026 The Agent ETA authors" in notice
    assert "@" not in notice
    for needed in ("tests/fixtures/sources/ATTRIBUTION.md", "CC BY 4.0", "Apache-2.0"):
        assert needed in notice


def test_every_package_declares_the_licence() -> None:
    projects = _tracked("*pyproject.toml")
    manifests = _tracked("*package.json")
    assert len(projects) >= 10 and len(manifests) >= 4
    for path in projects:
        assert tomllib.loads(path.read_text())["project"].get("license") == "Apache-2.0", path
    for path in manifests:
        assert json.loads(path.read_text()).get("license") == "Apache-2.0", path


@pytest.mark.parametrize("package", PUBLISHABLE)
@pytest.mark.parametrize("name", ["LICENSE", "NOTICE"])
def test_publishable_packages_carry_the_same_texts(package: str, name: str) -> None:
    assert (ROOT / package / name).read_bytes() == (ROOT / name).read_bytes()


def test_nothing_shipped_has_a_licence_nobody_has_decided_about() -> None:
    assert generator.conflicts(ROOT) == []


@pytest.mark.parametrize(
    ("name", "licence", "accepted"),
    [
        ("anything", "MIT", True),
        ("anything", "MIT OR Apache-2.0", True),
        ("anything", "GPL-3.0-only OR MIT", True),
        ("anything", "BSD-3-Clause AND 0BSD AND CC0-1.0", True),
        ("anything", "Apache-2.0 (PyPI; Windows only)", True),
        ("anything", "GPL-3.0-only", False),
        ("anything", "MIT AND GPL-2.0-only", False),
        ("anything", "AGPL-3.0-only", False),
        ("anything", "LGPL-3.0-only", False),
        ("anything", "SEE LICENSE IN FILE", False),
        ("psycopg", "LGPL-3.0-only", True),
        ("psycopg", "GPL-3.0-only", False),
    ],
)
def test_which_licences_pass(name: str, licence: str, accepted: bool) -> None:
    assert generator.acceptable(name, licence) is accepted

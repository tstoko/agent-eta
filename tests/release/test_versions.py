"""`docs/versioning.md` states the numbers the code declares, and one release has one number."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import eta_api
import eta_otel
import universal_eta
from eta_otel import MAPPING_VERSION
from eta_predictor.types import PREDICTOR_VERSION
from eta_schemas.events import SCHEMA_VERSION
from eta_schemas.history import HISTORY_SCHEMA_VERSION
from eta_workflow.simulate import SIMULATOR_VERSION

ROOT = Path(__file__).parents[2]


def _declared(path: str, pattern: str) -> set[str]:
    found = set(re.findall(pattern, (ROOT / path).read_text()))
    assert found, f"nothing matches {pattern} in {path}"
    return found


def _project(path: str) -> str:
    with (ROOT / path / "pyproject.toml").open("rb") as file:
        return str(tomllib.load(file)["project"]["version"])


def _package(path: str) -> str:
    return str(json.loads((ROOT / path / "package.json").read_text())["version"])


def _documented() -> dict[str, str]:
    """First two cells of every table row of the page."""
    rows = re.findall(
        r"^\| ([^|]+?) \| ([^|]+?) \|", (ROOT / "docs/versioning.md").read_text(), re.M
    )
    return dict(rows)


def test_every_installable_part_has_the_same_number() -> None:
    numbers = {
        _project("services/api"),
        eta_api.__version__,
        _project("packages/py_sdk"),
        universal_eta.__version__,
        _project("packages/otel_mapper"),
        eta_otel.__version__,
        _package("apps/extension"),
        _package("apps/dashboard"),
    }
    assert len(numbers) == 1, numbers


def test_the_two_predictors_share_their_version() -> None:
    typescript = _declared(
        "packages/local_predictor/src/config.ts", r'PREDICTOR_VERSION = "([^"]+)"'
    )
    assert typescript == {PREDICTOR_VERSION}


def test_the_page_states_what_the_code_declares() -> None:
    documented = _documented()
    (consent,) = _declared("apps/extension/src/storage/settings.ts", r"CONSENT_VERSION = (\d+)")
    adapters = _declared(
        "apps/extension/src/adapters/chatgpt.ts", r'adapterVersion: "([^"]+)"'
    ) | _declared("apps/extension/src/adapters/claude.ts", r'adapterVersion: "([^"]+)"')
    (adapter,) = adapters
    expected = {
        "Server `eta-api`": eta_api.__version__,
        "Python SDK `universal-eta`": universal_eta.__version__,
        "OpenTelemetry mapper `universal-eta-otel`": eta_otel.__version__,
        "Browser extension": _package("apps/extension"),
        "Dashboard": _package("apps/dashboard"),
        "Event schema": SCHEMA_VERSION,
        "History schema (public data)": HISTORY_SCHEMA_VERSION,
        "Predictor `similarity_survival_v1`": PREDICTOR_VERSION,
        "Workflow simulator": SIMULATOR_VERSION,
        "Site adapters (ChatGPT, Claude)": adapter,
        "OpenTelemetry mapping": MAPPING_VERSION,
        "Extension consent": consent,
    }
    assert {name: documented.get(name) for name in expected} == expected

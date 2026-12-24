"""`docs/capabilities.md` must say what the capability declarations in the code say."""

from __future__ import annotations

import importlib.util
import re
import shutil
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).parents[2]


def _load() -> ModuleType:
    path = ROOT / "infra" / "release" / "capabilities.py"
    spec = importlib.util.spec_from_file_location("eta_capabilities", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up there
    spec.loader.exec_module(module)
    return module


generator = _load()


def test_the_document_matches_the_code() -> None:
    document = (ROOT / "docs" / "capabilities.md").read_text()
    assert generator.generated_block(document) == generator.render(ROOT), (
        "the code's declarations changed: run `make capabilities` and review the difference"
    )


def test_every_capability_name_and_declaring_source_is_listed() -> None:
    from universal_eta.integrations.capabilities import CAPABILITY_NAMES

    table = generator.render(ROOT)
    for name in CAPABILITY_NAMES:
        assert f"| `{name}` |" in table
    for source in ("ChatGPT", "Claude", "OpenTelemetry GenAI spans", "OpenAI Agents SDK tracing"):
        assert source in table


def _copy(tmp_path: Path) -> Path:
    for relative in (
        "apps/extension/src/adapters",
        "apps/extension/scripts/manifest.mjs",
        "packages/data_sources/src/eta_data_sources/catalogue.toml",
        "uv.lock",
        "package-lock.json",
        "package.json",
        "pyproject.toml",
    ):
        source, target = ROOT / relative, tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copy(source, target)
    return tmp_path


@pytest.mark.parametrize(
    ("file", "old", "new"),
    [
        ("apps/extension/src/adapters/chatgpt.ts", '"run_start", ', ""),
        ("apps/extension/src/adapters/claude.ts", "Site: false", "Site: true"),
        ("apps/extension/scripts/manifest.mjs", '"120"', '"121"'),
        (
            "packages/data_sources/src/eta_data_sources/catalogue.toml",
            "has_retries = false",
            "has_retries = true",
        ),
    ],
)
def test_a_changed_declaration_changes_the_tables(
    tmp_path: Path, file: str, old: str, new: str
) -> None:
    root = _copy(tmp_path)
    before = generator.render(root)
    path = root / file
    changed = path.read_text().replace(old, new, 1)
    assert changed != path.read_text()
    path.write_text(changed)
    assert generator.render(root) != before


def test_an_unreadable_declaration_is_an_error_not_an_empty_cell(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    path = root / "apps/extension/src/adapters/chatgpt.ts"
    path.write_text(re.sub(r"capabilities: \[[^\]]*\]", "capabilities: CAPS", path.read_text()))
    with pytest.raises(ValueError, match="chatgpt"):
        generator.render(root)

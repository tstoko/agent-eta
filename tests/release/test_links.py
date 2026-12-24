"""Every relative link in the documentation works."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).parents[2]

#: Written in a parallel piece of work. Remove once the file is here.
PENDING = ("docs/security-review.md",)


def _load() -> ModuleType:
    path = ROOT / "infra" / "release" / "links.py"
    spec = importlib.util.spec_from_file_location("eta_links", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


checker = _load()


def test_no_document_has_a_broken_relative_link() -> None:
    waiting = tuple(name.rsplit("/", 1)[1] for name in PENDING if not (ROOT / name).exists())
    broken = [
        line
        for line in checker.problems(ROOT)
        if not (waiting and line.endswith(": no such file") and any(w in line for w in waiting))
    ]
    assert broken == []


def test_broken_files_and_headings_are_reported(tmp_path: Path) -> None:
    (tmp_path / "other.md").write_text("# Title\n\n## Two words, `code`!\n\n## Twice\n\n## Twice\n")
    page = tmp_path / "page.md"
    page.write_text(
        "[ok](other.md#two-words-code) [ok](other.md#twice-1) [web](https://example.invalid/x)\n"
        "[gone](missing.md) [heading](other.md#nothing) [here](#nowhere) `[code](x.md)`\n"
        "```\n[fenced](y.md)\n```\n"
    )
    assert checker.problems(tmp_path, [page]) == [
        "page.md: missing.md: no such file",
        "page.md: other.md#nothing: no such heading",
        "page.md: #nowhere: no such heading",
    ]

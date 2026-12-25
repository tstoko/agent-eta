"""Every relative link in the documentation works."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).parents[2]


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
    assert list(checker.problems(ROOT)) == []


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


def test_links_and_pictures_written_as_html_are_checked(tmp_path: Path) -> None:
    (tmp_path / "here.png").touch()
    page = tmp_path / "page.md"
    page.write_text(
        '<a href="#title"><picture><source srcset="here.png"><img src="here.png"></picture></a>\n'
        '<a href="https://example.invalid/x">web</a> `<img src="code.png">`\n# Title\n'
        '<source media="(x)" srcset="dark.png"><img alt="a" src="light.png"><a href="#none">x</a>\n'
    )
    assert checker.problems(tmp_path, [page]) == [
        "page.md: dark.png: no such file",
        "page.md: light.png: no such file",
        "page.md: #none: no such heading",
    ]

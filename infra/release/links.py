"""Relative links in the Markdown files must lead to a file, and their anchors to a heading.

Run as `make links`; `tests/release/test_links.py` runs it in CI. Web addresses are not checked.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).parents[2]
_LINK = re.compile(r"\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_HTML = re.compile(r"<[a-z][^>]*?\s(?:href|src|srcset)=\"([^\"\s]+)\"", re.IGNORECASE)
_EXTERNAL = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)


def documents(root: Path) -> list[Path]:
    """Markdown files that git tracks, or would if they were added."""
    command = ["git", "ls-files", "--cached", "--others", "--exclude-standard", "*.md"]
    out = subprocess.run(command, cwd=root, check=True, capture_output=True, text=True).stdout
    return [root / name for name in out.splitlines() if (root / name).is_file()]


def _prose(text: str) -> str:
    """Without fenced blocks, comments and code spans, where brackets are not links."""
    text = re.sub(r"^ *(```|~~~).*?^ *\1 *$", "", text, flags=re.M | re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    return re.sub(r"`[^`\n]*`", "`code`", text)


def anchors(text: str) -> set[str]:
    """The ids GitHub gives the headings."""
    text = re.sub(r"^ *(```|~~~).*?^ *\1 *$", "", text, flags=re.M | re.S)
    found: set[str] = set()
    seen: dict[str, int] = {}
    for heading in re.findall(r"^#{1,6}[ \t]+(.+?)[ \t#]*$", text, flags=re.M):
        heading = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)
        slug = re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")
        repeat = seen.get(slug, 0)
        seen[slug] = repeat + 1
        found.add(f"{slug}-{repeat}" if repeat else slug)
    return found


def problems(root: Path, files: list[Path] | None = None) -> list[str]:
    broken = []
    for document in documents(root) if files is None else files:
        text = _prose(document.read_text(encoding="utf-8"))
        for target in _LINK.findall(text) + _HTML.findall(text):
            if _EXTERNAL.match(target):
                continue
            path, _, anchor = unquote(target).partition("#")
            linked = (document.parent / path).resolve() if path else document.resolve()
            where = f"{document.relative_to(root)}: {target}"
            if not linked.exists():
                broken.append(f"{where}: no such file")
            elif not linked.is_relative_to(root.resolve()):
                broken.append(f"{where}: outside the repository")
            elif (
                anchor
                and linked.suffix == ".md"
                and anchor not in anchors(linked.read_text(encoding="utf-8"))
            ):
                broken.append(f"{where}: no such heading")
    return broken


def main() -> int:
    broken = problems(ROOT)
    for line in broken:
        print(line)
    print(f"{len(broken)} broken links")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())

"""Build small, committed, metadata-only fixtures from pinned upstream artifacts.

Selection is deterministic and documented; content-bearing fields are removed before writing.
Each fixture ships a ``FIXTURE.json`` with upstream lineage, the removed fields, and its own hash.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from eta_data_sources import Source, Use
from eta_data_sources.parsers import open_lines

from eta_data_pipeline.cache import artifact_path, sha256_file, verify


def _strip_fi(obj: dict[str, Any]) -> dict[str, Any]:
    for r in obj.get("requests") or []:
        r.pop("block_ids", None)
        r.pop("mutation", None)
        for t in r.get("tool_calls") or []:
            t.pop("arguments", None)
            if isinstance(t.get("subagent"), dict):
                _strip_fi(t["subagent"])
    return obj


def _strip_agenttrace(obj: dict[str, Any]) -> dict[str, Any]:
    obj.pop("prompt", None)
    for s in obj.get("spans") or []:
        s.pop("tool_input", None)
        s.pop("tool_output", None)
    for st in obj.get("llm_steps") or []:
        st.pop("model_output", None)
        st.pop("reasoning_content", None)
        st.pop("tool_calls", None)
    meta = obj.get("metadata") or {}
    for k in ("git_commit", "collector_git_commit", "fixture_version", "chat_template"):
        meta.pop(k, None)
    (meta.get("server_args_normalized") or {}).pop("api_base", None)
    return obj


STRIPPERS: dict[str, tuple[Callable[[dict[str, Any]], dict[str, Any]], list[str]]] = {
    "harvard_freeinference": (
        _strip_fi,
        ["requests[].block_ids", "requests[].mutation", "requests[].tool_calls[].arguments"],
    ),
    "uw_syfi_tracelab": (lambda o: o, []),
    "agenttrace": (
        _strip_agenttrace,
        [
            "prompt",
            "spans[].tool_input",
            "spans[].tool_output",
            "llm_steps[].model_output",
            "llm_steps[].reasoning_content",
            "llm_steps[].tool_calls",
            "metadata.git_commit",
            "metadata.collector_git_commit",
            "metadata.fixture_version",
            "metadata.chat_template",
            "metadata.server_args_normalized.api_base",
        ],
    ),
}


def make_fixture(
    source: Source,
    artifact_id: str,
    cache_dir: Path,
    out_dir: Path,
    *,
    groups: int,
    group_field: str,
) -> Path:
    """Take every upstream line belonging to the first ``groups`` distinct ``group_field``
    values (file order), strip content fields, and write ``sample.jsonl`` + ``FIXTURE.json``."""
    source.require(Use.REDISTRIBUTED_SAMPLE)
    artifact = source.artifact(artifact_id)
    path = artifact_path(cache_dir, source, artifact)
    verify(path, artifact.sha256, artifact.bytes)
    strip, removed = STRIPPERS[source.source_id]
    chosen: list[str] = []
    out_lines: list[str] = []
    upstream_lines: list[int] = []
    for line_no, text in open_lines(path, artifact.compression):
        obj = json.loads(text)
        g = str(obj.get(group_field))
        if g not in chosen:
            if len(chosen) >= groups:
                continue
            chosen.append(g)
        out_lines.append(json.dumps(strip(obj), separators=(",", ":"), sort_keys=True))
        upstream_lines.append(line_no)
    out_dir.mkdir(parents=True, exist_ok=True)
    sample = out_dir / "sample.jsonl"
    sample.write_text("\n".join(out_lines) + "\n")
    meta = {
        "file": "sample.jsonl",
        "fixture_sha256": sha256_file(sample),
        "lines": len(out_lines),
        "selection": f"all lines of the first {groups} distinct `{group_field}` values in "
        "upstream file order",
        "upstream_line_numbers": upstream_lines,
        "removed_fields": removed,
        "upstream": {
            "source_id": source.source_id,
            "artifact_id": artifact.artifact_id,
            "uri": artifact.uri,
            "revision": artifact.revision,
            "sha256": artifact.sha256,
        },
        "licence": source.licence,
        "attribution": source.attribution,
    }
    (out_dir / "FIXTURE.json").write_text(json.dumps(meta, indent=2) + "\n")
    return sample

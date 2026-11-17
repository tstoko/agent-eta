"""Pinned artifact cache. Downloads only on an explicit command, only for cleared sources."""

from __future__ import annotations

import hashlib
import shutil
import tempfile
import urllib.request
from pathlib import Path

from eta_data_sources import Artifact, Source, Use

DEFAULT_CACHE = Path(".data/source_cache")


class IntegrityError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def artifact_path(cache_dir: Path, source: Source, artifact: Artifact) -> Path:
    return cache_dir / source.source_id / artifact.revision / Path(artifact.path).name


def verify(path: Path, expected_sha256: str, expected_bytes: int | None = None) -> None:
    if not path.exists():
        raise FileNotFoundError(path)
    if expected_bytes is not None and path.stat().st_size != expected_bytes:
        raise IntegrityError(f"{path}: size {path.stat().st_size} != pinned {expected_bytes} bytes")
    actual = sha256_file(path)
    if actual != expected_sha256:
        raise IntegrityError(f"{path}: sha256 {actual} != pinned {expected_sha256}")


def fetch(source: Source, artifact: Artifact, cache_dir: Path = DEFAULT_CACHE) -> Path:
    """Download one pinned artifact (never a ``latest`` URL) and verify size and sha256."""
    source.require(Use.LOCAL_RESEARCH)
    if "/latest/" in artifact.uri or artifact.uri.rstrip("/").endswith("latest"):
        raise IntegrityError("refusing an unpinned 'latest' URL")
    dest = artifact_path(cache_dir, source, artifact)
    if dest.exists():
        verify(dest, artifact.sha256, artifact.bytes)
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
        tmp_path = Path(tmp.name)
        with urllib.request.urlopen(artifact.uri, timeout=60) as resp:
            shutil.copyfileobj(resp, tmp)
    try:
        verify(tmp_path, artifact.sha256, artifact.bytes)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    tmp_path.replace(dest)
    return dest

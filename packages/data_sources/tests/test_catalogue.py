from __future__ import annotations

import pytest
from eta_data_sources import CLEARED, RightsError, RightsStatus, Source, Use, load_catalogue
from eta_data_sources.parsers import PARSERS
from pydantic import ValidationError


def test_catalogue_loads_and_is_consistent() -> None:
    cat = load_catalogue()
    assert cat.catalogue_version >= 1
    for s in cat.sources:
        if s.parser is not None:
            assert s.parser in PARSERS, s.source_id
        if s.rights_status in CLEARED:
            assert s.artifacts, f"{s.source_id}: cleared sources must pin artifacts"
            assert s.licence != "unknown"
            assert s.attribution


def test_uncleared_sources_allow_nothing() -> None:
    cat = load_catalogue()
    blocked = [s for s in cat.sources if s.rights_status is RightsStatus.REVIEW_REQUIRED]
    assert {s.source_id for s in blocked} >= {
        "exgentic_agent_llm_traces_v2",
        "trace_commons_agent_traces",
    }
    for s in blocked:
        for use in Use:
            assert not s.allows(use)
            with pytest.raises(RightsError):
                s.require(use)


def test_approved_sources_never_allow_unapproved_uses() -> None:
    cat = load_catalogue()
    for sid in ("harvard_freeinference", "uw_syfi_tracelab", "agenttrace"):
        s = cat.get(sid)
        assert s.allows(Use.DERIVED_MODEL_TRAINING)
        assert not s.allows(Use.HOSTED_PRODUCTION)
        assert not s.allows(Use.CROSS_TENANT_POOLING)


def _base(**kw: object) -> dict[str, object]:
    return {
        "source_id": "x",
        "title": "x",
        "source_kind": "public_dataset",
        "source_uri": "https://example.invalid",
        "licence": "CC-BY-4.0",
        "licence_evidence": "card",
        "attribution": "x",
        **kw,
    }


def test_cannot_clear_unknown_licence_or_unreviewed() -> None:
    with pytest.raises(ValidationError):
        Source.model_validate(
            _base(
                licence="unknown",
                rights_status="approved",
                rights_reviewed_by="a",
                rights_reviewed_at="2026-11-17",
            )
        )
    with pytest.raises(ValidationError):
        Source.model_validate(_base(rights_status="metadata_only"))
    with pytest.raises(ValidationError):
        Source.model_validate(
            _base(rights_status="review_required", approved_uses=["local_research"])
        )


def test_rights_digest_changes_with_decision() -> None:
    s = load_catalogue().get("agenttrace")
    changed = s.model_copy(update={"approved_uses": [Use.LOCAL_RESEARCH]})
    assert s.rights_digest() != changed.rights_digest()

"""Sending already built events, which is what the integrations use."""

from __future__ import annotations

from typing import Any

from sdk_support import closed_port_url, stub_backend
from universal_eta import Client


def event(n: int) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "event_id": f"evt_{n}",
        "run_id": "run_1",
        "task_id": f"task_{n}",
        "source_type": "otel_imported",
        "source_name": "test",
        "event_type": "task_started",
        "occurred_at": "2026-01-01T00:00:00+00:00",
        "observed_at": "2026-01-01T00:00:00+00:00",
    }


def test_a_submitted_event_is_sent_as_it_is() -> None:
    with stub_backend() as stub, Client(stub.url) as eta:
        eta.submit_event(event(1))
        assert eta.flush()
    assert stub.events == [event(1)]
    assert stub.validated()[0].source_type == "otel_imported"


def test_a_disabled_client_ignores_submitted_events() -> None:
    eta = Client(None)
    eta.submit_event(event(1))
    assert eta.send_events([event(2)]).sent == 0
    assert eta.stats.dropped == 0


def test_send_events_blocks_until_every_batch_is_answered() -> None:
    with stub_backend() as stub, Client(stub.url, batch_size=2) as eta:
        stats = eta.send_events([event(n) for n in range(5)])
    assert [len(r["body"]["events"]) for r in stub.posts] == [2, 2, 1]
    assert (stats.sent, stats.duplicates, stats.dropped, stats.last_error) == (5, 0, 0, None)


def test_send_events_does_not_lose_events_to_the_queue_limit() -> None:
    with stub_backend() as stub, Client(stub.url, max_queue=2, batch_size=100) as eta:
        stats = eta.send_events([event(n) for n in range(250)])
    assert stats.sent == 250
    assert len(stub.events) == 250


def test_send_events_reports_only_its_own_counts_and_the_duplicates() -> None:
    with stub_backend() as stub, Client(stub.url) as eta:
        eta.send_events([event(1)])
        stub.fail_next(200, {"accepted": 0, "duplicates": 1, "conflicts": 0})
        stats = eta.send_events([event(1)])
        assert (stats.sent, stats.duplicates) == (1, 1)
        assert eta.stats.sent == 2


def test_send_events_names_the_reason_when_the_server_refuses() -> None:
    with stub_backend() as stub, Client(stub.url) as eta:
        stub.fail_next(401)
        stats = eta.send_events([event(1), event(2)])
    assert (stats.sent, stats.dropped_rejected, stats.last_error) == (0, 2, "HTTP 401")


def test_send_events_gives_up_on_an_unreachable_server() -> None:
    with Client(closed_port_url(), max_retries=1, backoff=0.01) as eta:
        stats = eta.send_events([event(1)])
    assert (stats.sent, stats.dropped_undelivered) == (0, 1)
    assert stats.last_error is not None


def test_send_events_counts_an_event_that_cannot_be_encoded() -> None:
    with stub_backend() as stub, Client(stub.url) as eta:
        stats = eta.send_events([{**event(1), "attributes": {"x": object()}}])
    assert stats.dropped_rejected == 1
    assert stub.posts == []

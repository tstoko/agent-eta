"""Delivery guarantees: the host is never broken or stalled, and content never leaves it."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest
import universal_eta
from sdk_support import closed_port_url, stub_backend
from universal_eta import Client
from universal_eta._transport import retry_after_seconds


def run_tasks(eta: Client, n: int) -> None:
    with eta.workflow("w") as wf:
        for i in range(n):
            with wf.task(f"t{i}"):
                pass


def fast(url: str, **kwargs: object) -> Client:
    options: dict[str, object] = {
        "timeout": 0.2,
        "flush_timeout": 0.5,
        "backoff": 0.01,
        "backoff_max": 0.02,
    }
    return Client(url, **{**options, **kwargs})  # type: ignore[arg-type]


def test_unreachable_backend_never_reaches_the_host() -> None:
    eta = fast(closed_port_url(), max_retries=2)
    started = time.monotonic()
    run_tasks(eta, 50)
    assert time.monotonic() - started < 0.5
    assert eta.flush(5.0) is False
    stats = eta.stats
    assert stats.sent == 0
    assert stats.dropped_undelivered == 152  # 50 x 3 task events + 2 run events
    assert eta.dropped_events == 152
    assert eta.close() is False


def test_slow_backend_does_not_stall_the_host_or_close() -> None:
    with stub_backend() as stub:
        stub.delay = 5.0
        eta = fast(stub.url, max_retries=10)
        started = time.monotonic()
        run_tasks(eta, 100)
        assert time.monotonic() - started < 0.5
        started = time.monotonic()
        assert eta.close() is False
        assert time.monotonic() - started < 1.5
        assert eta.dropped_events > 0


@pytest.mark.parametrize("status", [500, 503, 429])
def test_transient_errors_are_retried_with_the_same_event_ids(status: int) -> None:
    with stub_backend() as stub:
        stub.fail_next(status, times=2)
        with fast(stub.url) as eta:
            run_tasks(eta, 1)
            assert eta.flush(5.0) is True
        first, second = stub.posts[0]["body"], stub.posts[1]["body"]
        assert first == second  # byte-for-byte the same events, so ingestion stays idempotent
        assert len({e["event_id"] for e in stub.events}) == 5
        assert eta.stats.sent == 5 and eta.stats.dropped == 0


def test_retries_are_bounded() -> None:
    with stub_backend() as stub:
        stub.fail_next(500, times=100)
        eta = fast(stub.url, max_retries=2, batch_size=1000)
        with eta.workflow("w"):
            pass
        assert eta.flush(5.0) is False
        eta.close()
        sent_ids = [e["event_id"] for e in stub.events]
        assert len(sent_ids) <= 3 * 2  # at most 3 attempts for each of the 2 events
        assert eta.stats.dropped_undelivered == 2


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409])
def test_permanent_errors_are_not_retried(status: int) -> None:
    with stub_backend() as stub:
        stub.fail_next(status, times=100)
        eta = fast(stub.url, batch_size=1000)
        with eta.workflow("w"):
            pass
        assert eta.flush(5.0) is False
        eta.close()
        assert eta.stats.dropped_rejected == 2
        assert len(stub.events) == 2  # each event tried exactly once


def test_a_rejected_event_does_not_sink_the_rest_of_its_batch() -> None:
    with stub_backend() as stub:
        stub.delay = 0.1  # let the rest of the run queue up behind the first request
        eta = fast(stub.url, timeout=2.0, batch_size=1000)
        with eta.workflow("w") as wf:
            while not stub.posts:  # run_started is in flight
                time.sleep(0.005)
            for i in range(3):
                wf.task(f"t{i}")
            stub.fail_next(422, {"detail": {"invalid": [{"index": 1}]}})
        assert eta.flush(5.0) is False
        eta.close()
        rejected, resent = stub.posts[-2]["body"]["events"], stub.posts[-1]["body"]["events"]
        assert resent == rejected[:1] + rejected[2:]
        assert eta.stats.dropped_rejected == 1


def test_redirects_are_not_followed() -> None:
    with stub_backend() as target, stub_backend() as stub:
        # 302 first: urllib follows it for POSTs, replaying headers, unless told not to.
        stub.replies.append((302, {}, {"Location": f"{target.url}/v1/events"}))
        stub.replies.append((307, {}, {"Location": f"{target.url}/v1/events"}))
        with fast(stub.url, api_key="eta_secret") as eta:
            run_tasks(eta, 1)
        assert target.requests == []


def test_a_200_that_is_not_an_ingest_response_is_not_counted_as_sent() -> None:
    with stub_backend() as stub:
        stub.replies.extend([(200, b"<html>hi</html>", {})] * 10)
        with fast(stub.url, batch_size=1000) as eta:
            with eta.workflow("w"):
                pass
            assert eta.flush(5.0) is False
        assert eta.stats.sent == 0


def test_api_key_is_sent_as_a_bearer_token() -> None:
    with stub_backend() as stub:
        with Client(stub.url, api_key="eta_key") as eta:
            run_tasks(eta, 1)
        assert stub.posts[0]["headers"]["Authorization"] == "Bearer eta_key"
        assert stub.posts[0]["path"] == "/v1/events"


def test_a_key_is_not_sent_unencrypted_to_another_computer() -> None:
    for url in ("http://eta.example", "http://192.0.2.7:8000", "http://localhost.example"):
        with pytest.raises(ValueError, match="allow_insecure_http"):
            Client(url, api_key="eta_key")
    # Nothing secret, encrypted, this computer, or explicitly wanted (a private network).
    for url, options in (
        ("http://eta.example", {}),
        ("https://eta.example", {"api_key": "eta_key"}),
        ("http://127.0.0.1:1", {"api_key": "eta_key"}),
        ("http://api:8000", {"api_key": "eta_key", "allow_insecure_http": True}),
    ):
        Client(url, **options).close()  # type: ignore[arg-type]


@pytest.mark.parametrize("status", [429, 503])
def test_a_rate_limit_is_waited_out_as_the_server_asks(status: int) -> None:
    with stub_backend() as stub:
        stub.replies.append((status, {}, {"Retry-After": "1"}))
        with fast(stub.url, batch_size=1000) as eta:
            begun = time.monotonic()
            run_tasks(eta, 1)
            assert eta.flush(10.0) is True
            assert time.monotonic() - begun >= 0.9  # not the few milliseconds of ``fast``
        assert eta.stats.dropped == 0


def test_an_absurd_wait_is_cut_short_and_never_holds_the_host() -> None:
    assert retry_after_seconds("1e999") == retry_after_seconds("-3") == 0.0
    assert retry_after_seconds("Wed, 21 Oct 2026 07:28:00 GMT") == retry_after_seconds(None) == 0.0
    assert retry_after_seconds("86400") == 60.0
    with stub_backend() as stub:
        stub.replies.append((429, {}, {"Retry-After": "86400"}))
        eta = fast(stub.url)
        run_tasks(eta, 1)
        begun = time.monotonic()
        eta.close(0.3)
        assert time.monotonic() - begun < 2
        assert eta.stats.dropped_undelivered > 0


def test_queue_overflow_drops_the_oldest_and_counts_them() -> None:
    with stub_backend() as stub:
        stub.delay = 0.3
        eta = fast(stub.url, timeout=2.0, flush_timeout=5.0, max_queue=10, batch_size=5)
        run_tasks(eta, 40)  # 122 events
        eta.flush(5.0)
        stats = eta.stats
        eta.close()
        assert stats.dropped_queue_full > 0
        assert stats.sent + stats.dropped_queue_full == 122
        assert stats.queued == 0
        # The newest events survive, so the server ends on the true final state.
        assert stub.events[-1]["event_type"] == "run_completed"


def test_batches_respect_batch_size() -> None:
    with stub_backend() as stub:
        stub.delay = 0.05
        with Client(stub.url, batch_size=7) as eta:
            run_tasks(eta, 20)
            assert eta.flush(5.0)
        assert max(len(r["body"]["events"]) for r in stub.posts) <= 7
        assert len(stub.events) == 62


def test_many_threads_can_record_at_once() -> None:
    with stub_backend() as stub:
        with Client(stub.url) as eta:
            threads = [threading.Thread(target=run_tasks, args=(eta, 10)) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            assert eta.flush(5.0)
        assert len({e["event_id"] for e in stub.events}) == 8 * 32


@pytest.mark.parametrize("options", [{"enabled": False}, {"endpoint": None}])
def test_no_op_mode_sends_nothing_but_runs_the_code(options: dict[str, object]) -> None:
    with stub_backend() as stub:
        eta = Client(**{"endpoint": stub.url, **options})  # type: ignore[arg-type]
        before = threading.active_count()

        @eta.instrument()
        def f() -> int:
            return 3

        async def main() -> int:
            async with eta.workflow("w") as wf, wf.task("t"):
                return f()

        assert asyncio.run(main()) == 3
        with eta.workflow("w") as wf:
            a = wf.task("a")
            wf.task("b", depends_on=[a.id])
        assert a.id
        assert eta.flush() is True and eta.close() is True
        assert stub.requests == []
        assert eta.stats.sent == 0 and eta.dropped_events == 0
        assert threading.active_count() <= before + 1  # only asyncio's executor, if any


def test_recording_after_close_is_counted_and_harmless() -> None:
    with stub_backend() as stub:
        eta = Client(stub.url)
        eta.close()
        run_tasks(eta, 1)
        assert stub.requests == []
        assert eta.stats.dropped_undelivered == 5
        assert eta.close() is False


def test_async_client_context_manager_flushes() -> None:
    with stub_backend() as stub:

        async def main() -> None:
            async with Client(stub.url) as eta, eta.workflow("w"):
                pass

        asyncio.run(main())
        assert len(stub.events) == 2


def test_content_never_leaves_the_process(caplog: pytest.LogCaptureFixture) -> None:
    secret = "SECRET-7f3a"

    class Failure(Exception):
        pass

    with stub_backend() as stub:
        with Client(stub.url) as eta:

            @eta.instrument()
            def handle(prompt: str, *, token: str) -> str:
                raise Failure(f"could not answer {prompt} with {token}")

            with pytest.raises(Failure), eta.workflow("w"):
                handle(secret, token=secret)
            with eta.workflow("w") as wf, wf.task("t") as task:
                task.fail(secret)  # type: ignore[arg-type]
                task.retrying(secret)  # type: ignore[arg-type]
                task.start()
                with pytest.raises(Failure), task.tool("search"):
                    raise Failure(secret)
        wire = json.dumps([r["body"] for r in stub.posts])
        assert stub.events and secret not in wire
    assert secret not in caplog.text


def test_failed_delivery_logs_no_event_data(caplog: pytest.LogCaptureFixture) -> None:
    eta = fast(closed_port_url(), api_key="eta_supersecret", max_retries=1)
    with eta.workflow("w") as wf, wf.task("private-label"):
        pass
    eta.close()
    assert caplog.records, "a delivery failure should be logged once"
    assert "eta_supersecret" not in caplog.text and "private-label" not in caplog.text
    assert len([r for r in caplog.records if r.levelname == "WARNING"]) == 1


def test_an_internal_error_never_escapes(monkeypatch: pytest.MonkeyPatch) -> None:
    import universal_eta._client as internals

    def explode(*args: object, **kwargs: object) -> None:
        raise RuntimeError("bug in the SDK")

    monkeypatch.setattr(internals, "build_event", explode)
    with stub_backend() as stub, Client(stub.url) as eta:
        run_tasks(eta, 2)
        assert eta.dropped_events == 8


@pytest.mark.parametrize("url", ["localhost:8000", "ftp://x", "http://", ""])
def test_a_malformed_endpoint_fails_at_construction(url: str) -> None:
    with pytest.raises(ValueError):
        Client(url)


def test_a_client_that_was_never_closed_still_delivers_at_exit() -> None:
    script = textwrap.dedent(
        """
        import sys
        from universal_eta import Client
        eta = Client(sys.argv[1])
        with eta.workflow("w") as wf, wf.task("t"):
            pass
        """
    )
    src = str(Path(universal_eta.__file__).parents[1])
    with stub_backend() as stub:
        stub.delay = 0.1
        subprocess.run(
            [sys.executable, "-c", script, stub.url],
            env={**os.environ, "PYTHONPATH": src},
            check=True,
            timeout=30,
        )
        assert len(stub.events) == 5

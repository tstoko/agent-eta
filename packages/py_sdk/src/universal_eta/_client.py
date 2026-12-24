"""The public instrumentation API: ``Client``, ``Run`` and ``Task``.

Nothing here blocks on the network or raises because of the backend, and an exception raised by
the instrumented code always propagates unchanged.
"""

from __future__ import annotations

import asyncio
import atexit
import functools
import inspect
import itertools
import logging
from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from types import TracebackType
from typing import Any, Literal, Self, TypedDict, Unpack, cast

from universal_eta._events import (
    COMPLEXITY_BUCKETS,
    TASK_TYPES,
    build_event,
    count,
    error_type,
    exact_text,
    fraction,
    is_identifier,
    label_text,
    new_id,
    slug,
)
from universal_eta._forecast import (
    TaskForecast,
    WorkflowForecast,
    fetch_forecast,
    fetch_workflow_forecast,
)
from universal_eta._graph import WorkflowDeclaration, WorkflowGraph, declare
from universal_eta._transport import Http, Sender, Stats

log = logging.getLogger("universal_eta")

#: Entered runs and tasks, innermost last. Context variables follow asyncio tasks (and
#: ``asyncio.to_thread``) but not plain threads.
_RUNS: ContextVar[tuple[Run, ...]] = ContextVar("universal_eta_runs", default=())
_TASKS: ContextVar[tuple[Task, ...]] = ContextVar("universal_eta_tasks", default=())

_TERMINAL = frozenset({"completed", "failed", "cancelled"})

TaskTypeName = Literal["model_call", "agent_run", "tool_call", "user_defined"]
Complexity = Literal["small", "medium", "large", "xlarge"]


class TaskOptions(TypedDict, total=False):
    agent: str | None
    model: str | None
    provider: str | None
    category: str | None
    task_type: TaskTypeName
    input_tokens: int | None
    input_bytes: int | None
    complexity: Complexity | None
    depends_on: Task | str | Iterable[Task | str] | None
    #: Step of the declared graph this is, if not named like it.
    key: str | None
    #: Resource pool it runs in, whose capacity may be limited.
    pool: str | None


def check_options(options: Mapping[str, Any]) -> None:
    """A misspelled option is a programming error, as with any keyword argument."""
    unknown = sorted(set(options) - TaskOptions.__optional_keys__)
    if unknown:
        raise TypeError(f"unknown task option(s): {', '.join(unknown)}")


def _outcome(exc: BaseException | None) -> str:
    """Errors are failures; interrupts, exits and cancellation are cancellations."""
    if exc is None:
        return "completed"
    return "failed" if isinstance(exc, Exception) else "cancelled"


class Client:
    """Sends run and task telemetry to an ETA server.

    ``endpoint=None`` or ``enabled=False`` gives a no-op client: your code runs exactly as it
    would otherwise and nothing is sent.
    """

    def __init__(
        self,
        endpoint: str | None,
        api_key: str | None = None,
        *,
        enabled: bool = True,
        timeout: float = 2.0,
        flush_timeout: float = 2.0,
        max_queue: int = 10_000,
        batch_size: int = 100,
        max_retries: int = 3,
        backoff: float = 0.2,
        backoff_max: float = 5.0,
        allow_insecure_http: bool = False,
    ) -> None:
        self.flush_timeout = flush_timeout
        self._sequence = itertools.count(1)
        self._http: Http | None = None
        self._sender: Sender | None = None
        if not enabled or endpoint is None:
            return
        self._http = Http(endpoint, api_key, timeout, allow_insecure_http=allow_insecure_http)
        self._sender = Sender(
            self._http,
            max_queue=max_queue,
            batch_size=batch_size,
            max_retries=max_retries,
            backoff=backoff,
            backoff_max=backoff_max,
        )
        atexit.register(self.close)

    @property
    def enabled(self) -> bool:
        return self._sender is not None

    # --- runs and tasks --------------------------------------------------------------------

    def workflow(self, name: str, *, workflow_id: str | None = None) -> Run:
        """A new run of the named workflow. Each call is a separate execution."""
        return Run(self, workflow_id=slug(workflow_id) or slug(name))

    def run(self) -> Run:
        """A new run that does not belong to a named workflow."""
        return Run(self, workflow_id=None)

    def instrument[**P, R](
        self, name: str | None = None, **options: Unpack[TaskOptions]
    ) -> Callable[[Callable[P, R]], Callable[P, R]]:
        """Decorator: each call is one task in the current run, or in a run of its own.

        The task is named after the function. Arguments and return values are never recorded.
        """

        check_options(options)

        def decorate(fn: Callable[P, R]) -> Callable[P, R]:
            # A callable object is judged by its __call__.
            target = fn if inspect.isroutine(fn) else getattr(fn, "__call__", fn)  # noqa: B004
            if inspect.isgeneratorfunction(target) or inspect.isasyncgenfunction(target):
                raise TypeError("instrument() cannot time a generator; use a task context inside")
            label = name or str(getattr(fn, "__name__", "task"))
            if inspect.iscoroutinefunction(fn) or inspect.iscoroutinefunction(target):
                coroutine_fn = cast("Callable[P, Awaitable[Any]]", fn)

                @functools.wraps(fn)
                async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> Any:
                    with self._call_scope(label, options):
                        return await coroutine_fn(*args, **kwargs)

                return cast("Callable[P, R]", async_wrapper)

            @functools.wraps(fn)
            def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
                with self._call_scope(label, options):
                    return fn(*args, **kwargs)

            return wrapper

        return decorate

    @contextmanager
    def _call_scope(self, name: str, options: TaskOptions) -> Iterator[None]:
        current = next((r for r in reversed(_RUNS.get()) if r._client is self), None)
        if current is not None:
            with current.task(name, **options):
                yield
        else:
            with self.run() as run, run.task(name, **options):
                yield

    # --- reading ---------------------------------------------------------------------------

    def get_task_forecast(
        self, task: Task | str, *, quantiles: Iterable[float] = (0.5, 0.8, 0.9)
    ) -> TaskForecast:
        """Ask the server how long this task has left. Never raises; see ``reason``.

        Blocks for at most about ``timeout``. Events are sent in the background, so call
        :meth:`flush` first if the task was only just recorded.
        """
        task_id = task.id if isinstance(task, Task) else task
        if self._http is None:
            return TaskForecast(task_id=task_id, reason="disabled")
        return fetch_forecast(self._http, task_id, quantiles)

    async def aget_task_forecast(
        self, task: Task | str, *, quantiles: Iterable[float] = (0.5, 0.8, 0.9)
    ) -> TaskForecast:
        """:meth:`get_task_forecast` without blocking the event loop."""
        return await asyncio.to_thread(self.get_task_forecast, task, quantiles=quantiles)

    def get_workflow_forecast(
        self,
        workflow: Run | str,
        *,
        run_id: str | None = None,
        quantiles: Iterable[float] = (0.5, 0.8, 0.9),
    ) -> WorkflowForecast:
        """Ask when a run of a workflow completes, and each of its steps. Never raises.

        ``workflow`` is a run handle, or a workflow id (the latest run unless ``run_id`` is
        given). Like :meth:`get_task_forecast`, call :meth:`flush` first for recent events.
        """
        if isinstance(workflow, Run):
            workflow_id, run_id = workflow.workflow_id, workflow.id
        else:
            workflow_id = slug(workflow)
        if self._http is None:
            return WorkflowForecast(workflow_id, run_id, reason="disabled")
        return fetch_workflow_forecast(self._http, workflow_id, run_id, quantiles)

    async def aget_workflow_forecast(
        self,
        workflow: Run | str,
        *,
        run_id: str | None = None,
        quantiles: Iterable[float] = (0.5, 0.8, 0.9),
    ) -> WorkflowForecast:
        """:meth:`get_workflow_forecast` without blocking the event loop."""
        return await asyncio.to_thread(
            self.get_workflow_forecast, workflow, run_id=run_id, quantiles=quantiles
        )

    # --- declaring -------------------------------------------------------------------------

    def declare_workflow(
        self, name: str, graph: WorkflowGraph, *, workflow_id: str | None = None
    ) -> WorkflowDeclaration:
        """Tell the server which steps the workflow has, how they depend on each other and how
        large its pools are. Never raises; see ``reason``.

        Takes the same names as :meth:`workflow`. Replaces the graph the server had; sending the
        same one again changes nothing. Blocks for at most about ``timeout``.
        """
        target = slug(workflow_id) or slug(name)
        if self._http is None:
            return WorkflowDeclaration(target, reason="disabled")
        return declare(self._http, target, name, graph)

    async def adeclare_workflow(
        self, name: str, graph: WorkflowGraph, *, workflow_id: str | None = None
    ) -> WorkflowDeclaration:
        """:meth:`declare_workflow` without blocking the event loop."""
        return await asyncio.to_thread(self.declare_workflow, name, graph, workflow_id=workflow_id)

    # --- delivery --------------------------------------------------------------------------

    def submit_event(self, event: Mapping[str, Any]) -> None:
        """Queue an already built canonical event, for integrations. Never blocks or raises.

        The event is sent as it is: whoever builds it answers for what it contains.
        """
        if self._sender is None:
            return
        try:
            self._sender.put(dict(event))
        except Exception as exc:
            log.debug("could not record an ETA event (%s)", type(exc).__name__)
            self._sender.discard()

    def send_events(self, events: Iterable[Mapping[str, Any]]) -> Stats:
        """Send built events now and return what happened to them, for importing a file.

        Blocks until each batch is answered or given up on after the usual retries. Unlike
        :meth:`submit_event` nothing is dropped for lack of queue space. Never raises because of
        the backend.
        """
        if self._sender is None:
            return Stats()
        return self._sender.send_now([dict(event) for event in events])

    def _emit(self, **fields: Any) -> None:
        if self._sender is None:
            return
        try:
            self._sender.put(build_event(sequence=next(self._sequence), **fields))
        except Exception as exc:  # telemetry must never break the host
            log.debug("could not record an ETA event (%s)", type(exc).__name__)
            self._sender.discard()

    @property
    def stats(self) -> Stats:
        return self._sender.stats() if self._sender else Stats()

    @property
    def dropped_events(self) -> int:
        return self.stats.dropped

    def flush(self, timeout: float | None = None) -> bool:
        """Block for at most ``timeout`` seconds; True only if nothing is pending or lost."""
        if self._sender is None:
            return True
        return self._sender.flush(self.flush_timeout if timeout is None else timeout)

    def close(self, timeout: float | None = None) -> bool:
        """Flush within a time limit and stop. Same return value as :meth:`flush`."""
        if self._sender is None:
            return True
        atexit.unregister(self.close)
        return self._sender.close(self.flush_timeout if timeout is None else timeout)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await asyncio.to_thread(self.close)


class Run:
    """One execution of a workflow. Create with :meth:`Client.workflow` or :meth:`Client.run`."""

    def __init__(self, client: Client, *, workflow_id: str | None) -> None:
        self._client = client
        self._started = False
        self.id = new_id("run")
        self.workflow_id = workflow_id

    def task(self, name: str, **options: Unpack[TaskOptions]) -> Task:
        """Declare a task (queued). Enter it as a context manager, or call ``start()``."""
        return Task(self, name, options)

    def _emit(self, event_type: str, status: str | None = None) -> None:
        # The schema requires a task_id even for run events; this id is never used by a task.
        self._client._emit(
            event_type=event_type,
            run_id=self.id,
            task_id=f"{self.id}.run",
            workflow_id=self.workflow_id,
            status=status,
        )

    def __enter__(self) -> Self:
        if not self._started:
            self._started = True
            self._emit("run_started")
        _RUNS.set((*_RUNS.get(), self))
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        _RUNS.set(tuple(r for r in _RUNS.get() if r is not self))
        self._emit("run_completed", _outcome(exc))

    async def __aenter__(self) -> Self:
        return self.__enter__()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.__exit__(exc_type, exc, tb)


class Task:
    """One unit of work. Entering it again, or ``retrying()``, records a new attempt."""

    def __init__(self, run: Run, name: str, options: TaskOptions) -> None:
        check_options(options)
        self._run = run
        self._state = "pending"
        self._attempt = 1
        label = label_text(name, 1000) or "task"
        self.id = f"{(slug(label) or 'task')[:80]}-{new_id('t')[2:]}"

        parent = next((t for t in reversed(_TASKS.get()) if t._run is run), None)
        task_type = options.get("task_type", "user_defined")
        complexity = options.get("complexity")
        self._fields: dict[str, Any] = {
            "run_id": run.id,
            "task_id": self.id,
            "workflow_id": run.workflow_id,
            "parent_task_id": parent.id if parent else None,
            "agent_id": slug(options.get("agent")),
            "provider": exact_text(options.get("provider"), 100),
            "model_id": exact_text(options.get("model"), 200),
            "task_type": task_type if task_type in TASK_TYPES else "user_defined",
            "task_category": label_text(options.get("category") or label, 100),
        }
        self._attributes: dict[str, Any] = {
            "input_tokens": count(options.get("input_tokens")),
            "input_bytes": count(options.get("input_bytes")),
            "complexity_bucket": complexity if complexity in COMPLEXITY_BUCKETS else None,
            "task_key": slug(options.get("key")) or slug(label),
            "resource_pool": exact_text(options.get("pool"), 200),
        }
        self._emit("task_queued")
        for upstream in self._upstream_ids(options.get("depends_on")):
            self._emit("dependency_added", upstream_task_id=upstream)

    def _upstream_ids(self, depends_on: Task | str | Iterable[Task | str] | None) -> list[str]:
        if depends_on is None:
            return []
        if isinstance(depends_on, Task | str) or not isinstance(depends_on, Iterable):
            items: list[Any] = [depends_on]
        else:
            items = list(depends_on)
        ids: dict[str, None] = {}  # ordered set
        for item in items:
            value = item.id if isinstance(item, Task) else item
            if is_identifier(value) and value != self.id:
                ids[value] = None
            else:
                log.warning("ignored a depends_on entry that is not a task or task id")
        return list(ids)

    def _emit(self, event_type: str, **attributes: Any) -> None:
        if self._attempt <= 1000:  # schema limit
            attributes["attempt"] = self._attempt
        self._run._client._emit(
            event_type=event_type, attributes={**self._attributes, **attributes}, **self._fields
        )

    def _active(self) -> bool:
        if self._state in _TERMINAL:
            log.debug("ignored an ETA event for a task whose attempt already ended")
            return False
        return True

    # --- lifecycle -------------------------------------------------------------------------

    def start(self) -> None:
        """Start, resume after waiting/blocked, or begin the next attempt."""
        if self._state == "running":
            return
        if self._state in _TERMINAL:
            self.retrying()
        self._state = "running"
        self._emit("task_started")

    resume = start

    def complete(self) -> None:
        self._finish("completed")

    def fail(self, error: BaseException | type[BaseException] | None = None) -> None:
        """Mark this attempt failed. Only the exception's class name is sent."""
        self._finish("failed", error)

    def cancel(self) -> None:
        self._finish("cancelled")

    def _finish(self, state: str, error: object = None) -> None:
        if not self._active():
            return
        self._state = state
        self._emit(f"task_{state}", error_type=error_type(error))

    def retrying(self, error: BaseException | type[BaseException] | None = None) -> None:
        """A new attempt is coming. Call :meth:`start` when it actually begins."""
        self._attempt += 1
        self._state = "retrying"
        self._emit("task_retrying", error_type=error_type(error))

    def waiting(self) -> None:
        if self._active():
            self._state = "waiting"
            self._emit("task_waiting")

    def blocked(self) -> None:
        if self._active():
            self._state = "blocked"
            self._emit("task_blocked")

    def progress(self, done_fraction: float | None = None) -> None:
        """Report activity, optionally with the fraction done (0 to 1) if you know it."""
        if self._active():
            self._emit("task_progress", progress_fraction=fraction(done_fraction))

    # --- tools -----------------------------------------------------------------------------

    def tool_started(self, name: str) -> None:
        if self._active():
            self._emit("tool_started", tool_name=label_text(name, 200))

    def tool_finished(
        self, name: str, error: BaseException | type[BaseException] | None = None
    ) -> None:
        if self._active():
            self._emit(
                "tool_finished", tool_name=label_text(name, 200), error_type=error_type(error)
            )

    def tool(self, name: str) -> _ToolSpan:
        """Context manager (sync or async) for one tool call."""
        return _ToolSpan(self, name)

    # --- context manager -------------------------------------------------------------------

    def __enter__(self) -> Self:
        self.start()
        _TASKS.set((*_TASKS.get(), self))
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        _TASKS.set(tuple(t for t in _TASKS.get() if t is not self))
        self._finish(_outcome(exc), exc if isinstance(exc, Exception) else None)

    async def __aenter__(self) -> Self:
        return self.__enter__()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.__exit__(exc_type, exc, tb)


class _ToolSpan:
    def __init__(self, task: Task, name: str) -> None:
        self._task = task
        self._name = name

    def __enter__(self) -> None:
        self._task.tool_started(self._name)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._task.tool_finished(self._name, exc)

    async def __aenter__(self) -> None:
        self.__enter__()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.__exit__(exc_type, exc, tb)

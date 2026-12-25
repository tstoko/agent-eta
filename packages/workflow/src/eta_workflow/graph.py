"""Finish-to-start graphs: validation, cycles with their actual path, ordering."""

from __future__ import annotations

import heapq
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import Literal

#: ``(upstream, downstream)``: downstream may start only after upstream has finished.
Edge = tuple[str, str]
IssueKind = Literal["duplicate_task", "self_edge", "duplicate_edge", "unknown_task", "cycle"]


@dataclass(frozen=True)
class GraphIssue:
    kind: IssueKind
    message: str
    #: The tasks involved. For a cycle this is the path, with the first task repeated at the end.
    task_ids: tuple[str, ...]


class GraphError(ValueError):
    def __init__(self, issues: Collection[GraphIssue]) -> None:
        super().__init__("; ".join(i.message for i in issues))
        self.issues = tuple(issues)


def check_graph(task_ids: Iterable[str], edges: Iterable[Edge]) -> list[GraphIssue]:
    """Every problem of the graph; an empty list means it is a valid DAG."""
    issues: list[GraphIssue] = []
    known: set[str] = set()
    for task_id in task_ids:
        if task_id in known:
            message = f"task {task_id!r} is declared more than once"
            issues.append(GraphIssue("duplicate_task", message, (task_id,)))
        known.add(task_id)
    usable: set[Edge] = set()
    for up, down in edges:
        name = f"{up!r} -> {down!r}"
        if up == down:
            issues.append(GraphIssue("self_edge", f"task {up!r} depends on itself", (up,)))
        elif (up, down) in usable:
            message = f"dependency {name} is declared more than once"
            issues.append(GraphIssue("duplicate_edge", message, (up, down)))
        elif missing := [t for t in (up, down) if t not in known]:
            names = " and ".join(map(repr, missing))
            message = f"dependency {name} refers to unknown task {names}"
            issues.append(GraphIssue("unknown_task", message, (up, down)))
        else:
            usable.add((up, down))
    if (cycle := find_cycle(known, usable)) is not None:
        issues.append(_cycle_issue(cycle))
    return issues


def _cycle_issue(cycle: tuple[str, ...]) -> GraphIssue:
    return GraphIssue("cycle", "dependency cycle: " + " -> ".join(cycle), cycle)


def find_cycle(task_ids: Iterable[str], edges: Iterable[Edge]) -> tuple[str, ...] | None:
    """One cycle as a path that ends where it began, or ``None``.

    The same graph always gives the same answer, whatever order it is passed in.
    """
    downstream: dict[str, list[str]] = {t: [] for t in task_ids}
    for up, down in sorted(edges):
        downstream[up].append(down)
    finished: set[str] = set()
    for root in sorted(downstream):
        if root in finished:
            continue
        path, on_path = [root], {root}
        pending = [iter(downstream[root])]
        while pending:
            for following in pending[-1]:
                if following in on_path:
                    loop = path[path.index(following) :]
                    first = loop.index(min(loop))
                    loop = loop[first:] + loop[:first]
                    return (*loop, loop[0])
                if following not in finished:
                    path.append(following)
                    on_path.add(following)
                    pending.append(iter(downstream[following]))
                    break
            else:
                pending.pop()
                done = path.pop()
                on_path.discard(done)
                finished.add(done)
    return None


def topological_order(task_ids: Iterable[str], edges: Iterable[Edge]) -> list[str]:
    """Upstream before downstream; ties by id. Raises ``GraphError`` for a cycle."""
    downstream: dict[str, list[str]] = {t: [] for t in task_ids}
    unmet = dict.fromkeys(downstream, 0)
    edges = list(edges)
    for up, down in edges:
        downstream[up].append(down)
        unmet[down] += 1
    ready = [t for t, n in unmet.items() if n == 0]
    heapq.heapify(ready)
    order = []
    while ready:
        task_id = heapq.heappop(ready)
        order.append(task_id)
        for down in downstream[task_id]:
            unmet[down] -= 1
            if unmet[down] == 0:
                heapq.heappush(ready, down)
    if len(order) < len(downstream):
        cycle = find_cycle(downstream, edges)
        assert cycle is not None
        raise GraphError([_cycle_issue(cycle)])
    return order


def descendants(roots: Iterable[str], edges: Iterable[Edge]) -> set[str]:
    """Everything that directly or indirectly waits for ``roots`` (not including them, unless
    one waits for another)."""
    downstream: dict[str, list[str]] = {}
    for up, down in edges:
        downstream.setdefault(up, []).append(down)
    found: set[str] = set()
    pending = list(roots)
    while pending:
        for down in downstream.get(pending.pop(), ()):
            if down not in found:
                found.add(down)
                pending.append(down)
    return found

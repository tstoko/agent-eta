"""Graph validation: every problem is named, cycles are reported with their actual path."""

from __future__ import annotations

import itertools
import random

import pytest
from eta_workflow import GraphError, GraphIssue, check_graph, find_cycle, topological_order


def kinds(issues: list[GraphIssue]) -> list[str]:
    return [i.kind for i in issues]


def test_a_valid_graph_has_no_issues() -> None:
    assert check_graph(["a", "b", "c"], [("a", "c"), ("b", "c")]) == []


def test_empty_and_edgeless_graphs_are_valid() -> None:
    assert check_graph([], []) == []
    assert check_graph(["a"], []) == []


def test_cycle_is_reported_as_the_path_that_closes_it() -> None:
    edges = [("x", "b"), ("b", "c"), ("c", "d"), ("d", "b"), ("d", "e")]
    [issue] = check_graph("xbcde", edges)
    assert issue.kind == "cycle"
    assert issue.task_ids == ("b", "c", "d", "b")
    assert "b -> c -> d -> b" in issue.message


def test_each_other_problem_is_named() -> None:
    issues = check_graph(
        ["a", "b", "b"], [("a", "a"), ("a", "b"), ("a", "b"), ("a", "ghost"), ("b", "ghost")]
    )
    assert kinds(issues) == [
        "duplicate_task",
        "self_edge",
        "duplicate_edge",
        "unknown_task",
        "unknown_task",
    ]
    assert issues[3].task_ids == ("a", "ghost") and "'ghost'" in issues[3].message


def test_cycle_report_does_not_depend_on_input_order() -> None:
    nodes = list("abcdefgh")
    edges = [("a", "b"), ("b", "c"), ("c", "a"), ("d", "e"), ("e", "f"), ("f", "d"), ("a", "g")]
    expected = find_cycle(nodes, edges)
    rng = random.Random(3)
    for _ in range(30):
        rng.shuffle(nodes)
        rng.shuffle(edges)
        assert find_cycle(nodes, edges) == expected


def test_random_graphs_every_reported_cycle_is_real_and_none_is_missed() -> None:
    rng = random.Random(11)
    seen = {True: 0, False: 0}
    for _ in range(400):
        n = rng.randint(2, 9)
        nodes = [f"t{i}" for i in range(n)]
        pairs = [(u, d) for u in nodes for d in nodes if u != d]
        edges = rng.sample(pairs, rng.randint(1, min(len(pairs), 2 * n)))
        cycle = find_cycle(nodes, edges)
        # Independent oracle: transitive closure.
        reach = {u: {d for x, d in edges if x == u} for u in nodes}
        for k in nodes:
            for u in nodes:
                if k in reach[u]:
                    reach[u] |= reach[k]
        cyclic = any(u in reach[u] for u in nodes)
        seen[cyclic] += 1
        assert (cycle is not None) == cyclic
        if cycle is not None:
            assert cycle[0] == cycle[-1] and len(set(cycle)) == len(cycle) - 1
            assert all(step in edges for step in itertools.pairwise(cycle))
        else:
            order = topological_order(nodes, edges)
            assert sorted(order) == nodes
            assert all(order.index(u) < order.index(d) for u, d in edges)
    assert min(seen.values()) > 50


def test_topological_order_rejects_a_cycle_with_the_issue() -> None:
    with pytest.raises(GraphError) as caught:
        topological_order("ab", [("a", "b"), ("b", "a")])
    assert caught.value.issues[0].task_ids == ("a", "b", "a")


def test_a_very_long_chain_does_not_hit_the_recursion_limit() -> None:
    nodes = [f"t{i:05d}" for i in range(20_000)]
    edges = list(itertools.pairwise(nodes))
    assert find_cycle(nodes, edges) is None
    cycle = find_cycle(nodes, [*edges, (nodes[-1], nodes[0])])
    assert cycle is not None and len(cycle) == 20_001

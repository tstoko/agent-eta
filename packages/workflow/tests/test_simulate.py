"""The simulator against hand-computed schedules, an event-loop oracle and known distributions."""

from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Any

import event_loop
import numpy as np
import pytest
from eta_workflow import (
    Fixed,
    GraphError,
    Problem,
    SimTask,
    Simulation,
    SimulationConfig,
    simulate,
)
from eta_workflow.simulate import NEVER

Edges = Sequence[tuple[str, str]]


@dataclass(frozen=True)
class Exponential:
    mean: float

    def sample_remaining(self, size: int, rng: np.random.Generator) -> Any:
        return rng.exponential(self.mean, size)


@dataclass(frozen=True)
class Tail:
    """``seconds``, except for a share of draws beyond supported history."""

    seconds: float
    beyond: float

    def sample_remaining(self, size: int, rng: np.random.Generator) -> Any:
        return np.where(rng.random(size) < self.beyond, np.inf, self.seconds)


def pending(task_id: str, seconds: float, **kw: Any) -> SimTask:
    return SimTask(task_id, "pending", Fixed(seconds), **kw)


def running(task_id: str, seconds: float, **kw: Any) -> SimTask:
    return SimTask(task_id, "running", Fixed(seconds), **kw)


def sim(
    tasks: Sequence[SimTask],
    edges: Edges = (),
    capacity: Mapping[str, int] | None = None,
    **kw: Any,
) -> Simulation:
    return simulate(tasks, edges, capacity or {}, SimulationConfig(**{"runs": 200, **kw}))


def p50(s: Simulation, task_id: str) -> tuple[float | None, float | None]:
    t = s.tasks[task_id]
    return t.start[0.5], t.finish[0.5]


# --- hand-computed schedules --------------------------------------------------------------------


def test_reference_example_parallel_then_join_is_ten_not_fourteen() -> None:
    s = sim([running("A", 4), running("B", 7), pending("C", 3)], [("A", "C"), ("B", "C")])
    assert set(s.completion.quantiles.values()) == {10.0}
    assert s.completion.support == 1.0 and s.reason is None
    assert p50(s, "C") == (7.0, 10.0)
    assert {t: s.tasks[t].criticality for t in "ABC"} == {"A": 0.0, "B": 1.0, "C": 1.0}
    assert s.critical_path == ("B", "C") and s.critical_path_share == 1.0
    assert [b.task_id for b in s.bottlenecks] == ["B", "C"]


def test_serial_chain_adds_up() -> None:
    s = sim([running("A", 4), pending("B", 7), pending("C", 3)], [("A", "B"), ("B", "C")])
    assert [p50(s, t) for t in "BC"] == [(4.0, 11.0), (11.0, 14.0)]
    assert s.completion.quantiles[0.9] == 14.0
    assert all(s.tasks[t].criticality == 1.0 for t in "ABC")
    # Every link is critical; the longest one is the bottleneck.
    assert [b.task_id for b in s.bottlenecks] == ["B", "A", "C"]
    assert s.bottlenecks[0].critical_seconds == 7.0


def test_ready_tasks_start_now_and_running_tasks_have_no_predicted_start() -> None:
    s = sim([running("A", 4), pending("B", 2)])
    assert p50(s, "B") == (0.0, 2.0)
    assert s.tasks["A"].start == {} and s.tasks["A"].finish[0.5] == 4.0


def test_capacity_one_serialises_and_makes_the_slot_holder_critical() -> None:
    tasks = [running("A", 5, pool="gpu"), pending("B", 2, pool="gpu")]
    free, tight = sim(tasks), sim(tasks, capacity={"gpu": 1})
    assert (free.completion.quantiles[0.5], tight.completion.quantiles[0.5]) == (5.0, 7.0)
    assert p50(tight, "B") == (5.0, 7.0)
    assert tight.tasks["A"].criticality == 1.0  # B waits for A's slot, not for an edge
    assert tight.tasks["B"].slot_wait_share == 1.0 and free.tasks["B"].slot_wait_share == 0.0


def test_capacity_two_with_four_tasks() -> None:
    tasks = [pending(t, d, pool="p") for t, d in [("A", 3), ("B", 5), ("C", 4), ("D", 1)]]
    s = sim(tasks, capacity={"p": 2})
    assert [p50(s, t) for t in "ABCD"] == [(0.0, 3.0), (0.0, 5.0), (3.0, 7.0), (5.0, 6.0)]
    assert s.completion.quantiles[0.5] == 7.0


def test_more_running_tasks_than_capacity_must_drain_first() -> None:
    tasks = [running(t, d, pool="p") for t, d in [("A", 2), ("B", 4), ("C", 9)]]
    s = sim([*tasks, pending("D", 1, pool="p")], capacity={"p": 1})
    assert p50(s, "D") == (9.0, 10.0)
    assert p50(sim([*tasks, pending("D", 1, pool="p")], capacity={"p": 2}), "D") == (4.0, 5.0)


def test_slots_go_to_the_task_that_was_ready_first_then_by_queue_position() -> None:
    late = [
        running("hold", 10, pool="p"),
        running("x", 3),
        running("y", 5),
        pending("after_y", 1, pool="p"),
        pending("zz_after_x", 1, pool="p"),
    ]
    s = sim(late, [("x", "zz_after_x"), ("y", "after_y")], {"p": 1})
    assert p50(s, "zz_after_x")[0] == 10.0 and p50(s, "after_y")[0] == 11.0
    queued = [pending("a", 1, pool="p", queue_position=2), pending("b", 1, pool="p")]
    assert p50(sim(queued, capacity={"p": 1}), "b")[0] == 0.0


def test_other_pools_and_tasks_without_a_pool_do_not_compete() -> None:
    tasks = [running("A", 5, pool="p"), pending("B", 1, pool="q"), pending("C", 1)]
    s = sim(tasks, capacity={"p": 1, "q": 1})
    assert p50(s, "B")[0] == 0.0 and p50(s, "C")[0] == 0.0


def test_finished_upstream_no_longer_constrains() -> None:
    done = SimTask("A", "completed")
    s = sim([done, pending("B", 3)], [("A", "B")])
    assert p50(s, "B") == (0.0, 3.0)
    assert "A" not in s.tasks


def test_a_task_that_started_before_its_dependency_finished_keeps_running() -> None:
    s = sim([running("A", 9), running("B", 3)], [("A", "B")])
    assert s.tasks["B"].finish[0.5] == 3.0
    assert s.tasks["B"].waiting_for == ()


def test_everything_finished() -> None:
    s = sim([SimTask("A", "completed")])
    assert s.finished and s.completion.quantiles[0.5] is None


# --- status and unknowns ------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["failed", "cancelled"])
def test_failed_or_cancelled_upstream_blocks_downstream_until_a_retry_runs(status: Any) -> None:
    edges = [("A", "B"), ("B", "C")]
    rest = [pending("B", 2), pending("C", 3), running("X", 4)]
    s = sim([SimTask("A", status), *rest], edges)
    assert p50(s, "B") == (None, None) and p50(s, "C") == (None, None)
    for t in "BC":
        assert s.tasks[t].reason == Problem("blocked", f"upstream_{status}")
        assert [limit.task_id for limit in s.tasks[t].limited_by] == ["A"]
    assert s.tasks["X"].finish[0.5] == 4.0  # unrelated work keeps its forecast
    assert s.completion.quantiles[0.5] is None
    assert s.reason == Problem("blocked", f"task_{status}")

    announced = sim([SimTask("A", "retrying", Fixed(6)), *rest], edges)
    assert announced.tasks["B"].reason == Problem("unknown", "upstream_unpredictable")
    retried = sim([running("A", 6), *rest], edges)
    assert p50(retried, "C") == (8.0, 11.0) and retried.completion.quantiles[0.5] == 11.0


def test_a_cancelled_task_nothing_waits_for_can_be_left_out_of_completion() -> None:
    tasks = [SimTask("A", "cancelled", counts=False), running("B", 4)]
    assert sim(tasks).completion.quantiles[0.5] == 4.0


@pytest.mark.parametrize("status", ["waiting", "blocked"])
def test_waiting_with_all_dependencies_finished_is_waiting_for_something_unknown(
    status: Any,
) -> None:
    tasks = [SimTask("A", "completed"), SimTask("B", status, Fixed(2)), pending("C", 1)]
    s = sim(tasks, [("A", "B"), ("B", "C")])
    assert s.tasks["B"].reason == Problem("unknown", f"{status}_time_unknown")
    assert s.tasks["C"].reason == Problem("unknown", "upstream_unpredictable")


def test_waiting_with_an_unfinished_dependency_starts_when_it_finishes() -> None:
    s = sim([running("A", 4), SimTask("B", "waiting", Fixed(2))], [("A", "B")])
    assert p50(s, "B") == (4.0, 6.0) and s.tasks["B"].waiting_for == ("A",)


def test_missing_duration_affects_only_itself_and_what_depends_on_it() -> None:
    nothing = Problem("insufficient_history", "no_comparable_history")
    tasks = [
        running("A", 4),
        SimTask("B", "pending", nothing),
        pending("C", 1),
        running("D", 2),
        pending("E", 5),
    ]
    s = sim(tasks, [("A", "B"), ("B", "C"), ("D", "E")])
    assert p50(s, "B") == (4.0, None)  # when it starts is known, how long it takes is not
    assert s.tasks["B"].reason == nothing
    assert p50(s, "C") == (None, None)
    assert s.tasks["C"].reason == Problem("insufficient_history", "upstream_unpredictable")
    assert s.tasks["C"].limited_by[0].task_id == "B"
    assert p50(s, "E") == (2.0, 7.0)
    assert s.reason == nothing and s.limited_by[0].task_id == "B"


def test_a_slot_held_for_an_unknown_time_is_named() -> None:
    nothing = Problem("insufficient_history", "no_comparable_history")
    holder = SimTask("A", "running", nothing, pool="p")
    s = sim([holder, pending("B", 1, pool="p"), pending("C", 1)], capacity={"p": 1})
    assert s.tasks["B"].reason == Problem("insufficient_history", "slot_unpredictable")
    assert s.tasks["B"].limited_by[0].task_id == "A"
    assert p50(s, "C") == (0.0, 1.0)


def test_held_tasks_never_start_and_never_take_a_slot() -> None:
    hold = Problem("blocked", "dependency_cycle")
    tasks = [pending("A", 1, pool="p", hold=hold), pending("B", 2, pool="p")]
    s = sim(tasks, capacity={"p": 1})
    assert s.tasks["A"].reason == hold and p50(s, "B") == (0.0, 2.0)


def test_draws_beyond_history_make_only_the_quantiles_they_reach_null() -> None:
    s = sim(
        [SimTask("A", "running", Tail(5, beyond=0.15)), pending("B", 2)],
        [("A", "B")],
        runs=4000,
        quantiles=(0.5, 0.8, 0.9),
    )
    assert s.completion.quantiles == {0.5: 7.0, 0.8: 7.0, 0.9: None}
    assert s.completion.support == pytest.approx(0.85, abs=0.02)
    assert s.reason is None  # there is a forecast ...
    [limit] = s.limited_by  # ... and the reason its upper end is missing
    assert limit.task_id == "A"
    assert limit.problem == Problem("insufficient_history", "beyond_supported_history")
    assert limit.share == pytest.approx(0.15, abs=0.02)
    assert s.tasks["B"].start[0.9] is None


def test_without_a_supported_median_no_quantile_is_given() -> None:
    s = sim([SimTask("A", "running", Tail(5, beyond=0.6))], quantiles=(0.2, 0.5))
    assert s.tasks["A"].finish == {0.2: None, 0.5: None}
    assert s.tasks["A"].reason == Problem("insufficient_history", "beyond_supported_history")


def test_tasks_left_out_of_completion_are_still_forecast() -> None:
    s = sim([running("A", 4), running("nested", 9, counts=False)])
    assert s.completion.quantiles[0.5] == 4.0 and s.tasks["nested"].finish[0.5] == 9.0
    assert s.tasks["nested"].criticality == 0.0


# --- invariants ---------------------------------------------------------------------------------


def test_invalid_input_is_rejected() -> None:
    with pytest.raises(GraphError, match="A -> B -> A"):
        sim([pending("A", 1), pending("B", 1)], [("A", "B"), ("B", "A")])
    with pytest.raises(GraphError, match="unknown task 'Z'"):
        sim([pending("A", 1)], [("Z", "A")])
    with pytest.raises(ValueError, match="capacity"):
        sim([pending("A", 1, pool="p")], capacity={"p": 0})
    with pytest.raises(ValueError, match="runs"):
        SimulationConfig(runs=0)
    with pytest.raises(ValueError, match="quantile"):
        SimulationConfig(quantiles=(0.5, 1.0))


def random_case(rng: random.Random, spread: str = "continuous") -> dict[str, Any]:
    n = rng.randint(1, 9)
    names = [f"t{i}" for i in range(n)]
    draw = (lambda: rng.uniform(0.1, 10)) if spread == "continuous" else (lambda: rng.randint(1, 4))
    edges = [(a, b) for i, a in enumerate(names) for b in names[i + 1 :] if rng.random() < 0.3]
    live = frozenset(t for t in names if not any(d == t for _, d in edges) and rng.random() < 0.6)
    pools = {t: rng.choice("pq") for t in names if rng.random() < 0.7}
    return {
        "seconds": {t: float(draw()) for t in names},
        "edges": edges,
        "running": live,
        "pool_of": pools,
        "capacity": {"p": rng.randint(1, 3), "q": rng.randint(1, 2)},
    }


def run_case(case: dict[str, Any], **kw: Any) -> Simulation:
    tasks = [
        SimTask(
            t,
            "running" if t in case["running"] else "pending",
            Fixed(s),
            pool=case["pool_of"].get(t),
        )
        for t, s in case["seconds"].items()
    ]
    return sim(tasks, case["edges"], case["capacity"], **{"runs": 1, **kw})


@pytest.mark.parametrize("spread", ["continuous", "ties"])
def test_schedules_equal_a_plain_event_loop(spread: str) -> None:
    rng = random.Random(5)
    limited = 0
    for _ in range(400):
        case = random_case(rng, spread)
        if rng.random() < 0.3:  # one task that never ends, holding its slot
            case["seconds"][rng.choice(list(case["seconds"]))] = math.inf
        expected = event_loop.run(**case)
        s = run_case(case)
        for t, (start, finish) in expected.items():
            got = s.tasks[t]
            if t not in case["running"]:
                assert (got.start[0.5] is None) == math.isinf(start)
                assert got.start[0.5] is None or got.start[0.5] == pytest.approx(start)
                limited += got.slot_wait_share > 0
            assert (got.finish[0.5] is None) == math.isinf(finish)
            assert got.finish[0.5] is None or got.finish[0.5] == pytest.approx(finish)
    assert limited > 100  # the comparison really exercised slot contention


def test_critical_tasks_are_exactly_those_whose_delay_delays_the_workflow() -> None:
    """Oracle: lengthen one task by a hair and see whether the whole schedule ends later."""
    rng = random.Random(8)
    through_slot = 0
    for _ in range(300):
        case = random_case(rng)
        s = run_case(case)
        end = max(f for _, f in event_loop.run(**case).values())
        for t in case["seconds"]:
            longer = {**case, "seconds": {**case["seconds"], t: case["seconds"][t] + 1e-7}}
            delayed = max(f for _, f in event_loop.run(**longer).values()) > end + 1e-9
            assert s.tasks[t].criticality == float(delayed), (case, t)
            waits = {u for u, d in case["edges"] if u == t}
            through_slot += delayed and not waits and s.tasks[t].finish[0.5] < end - 1e-6
    assert through_slot > 25  # delays passed on only by a slot are covered


def test_unlimited_and_ample_capacity_agree() -> None:
    rng = random.Random(9)
    for _ in range(60):
        case = random_case(rng)
        unlimited, ample = {**case, "capacity": {}}, {**case, "capacity": {"p": 50, "q": 50}}
        # One slot fewer than members forces the general scheduler on an otherwise free pool.
        a, b = run_case(unlimited), run_case(ample)
        assert a.tasks == b.tasks and a.completion == b.completion


def test_adding_a_dependency_never_makes_a_deterministic_start_earlier() -> None:
    # With limited capacity this is false in general (Graham's scheduling anomalies).
    rng = random.Random(10)
    for _ in range(200):
        case = {**random_case(rng), "capacity": {}}
        names = list(case["seconds"])
        if len(names) < 2:
            continue
        i, j = sorted(rng.sample(range(len(names)), 2))
        if (names[i], names[j]) in case["edges"] or names[j] in case["running"]:
            continue
        more = {**case, "edges": [*case["edges"], (names[i], names[j])]}
        before, after = run_case(case), run_case(more)
        for t in names:
            if t not in case["running"]:
                assert after.tasks[t].start[0.5] >= before.tasks[t].start[0.5]


def stochastic(rng: random.Random) -> tuple[list[SimTask], Edges, dict[str, int]]:
    case = random_case(rng)
    tasks = []
    for t, s in case["seconds"].items():
        law = Tail(s, 0.05) if rng.random() < 0.3 else Exponential(s)
        status: Any = "running" if t in case["running"] else "pending"
        tasks.append(SimTask(t, status, law, pool=case["pool_of"].get(t)))
    return tasks, case["edges"], case["capacity"]


def test_quantiles_are_ordered_and_never_before_now() -> None:
    rng = random.Random(12)
    grid = (0.1, 0.2, 0.5, 0.8, 0.9)
    for _ in range(80):
        s = sim(*stochastic(rng), quantiles=grid)
        for estimate in [s.completion.quantiles, *(t.finish for t in s.tasks.values())]:
            known = [v for v in estimate.values() if v is not None]
            assert known == sorted(known) and all(v >= 0 for v in known)
            missing = [q for q, v in estimate.items() if v is None]
            assert missing == list(grid[len(known) :])  # only ever the upper end
        for t in s.tasks.values():
            for q, start in t.start.items():
                if start is not None and t.finish[q] is not None:
                    assert 0 <= start <= t.finish[q]


def test_every_missing_number_has_a_named_cause_whatever_the_statuses() -> None:
    rng = random.Random(14)
    nothing = Problem("insufficient_history", "no_comparable_history")
    others = ["waiting", "blocked", "retrying", "failed", "cancelled", "completed", "unknown"]
    missing = 0
    for _ in range(400):
        tasks, edges, capacity = stochastic(rng)
        mixed = []
        for t in tasks:
            if rng.random() < 0.3:
                t = replace(t, status=rng.choice(others))
            if rng.random() < 0.15:
                t = replace(t, duration=nothing)
            if rng.random() < 0.3 and not isinstance(t.duration, Problem):
                t = replace(t, duration=Tail(3, rng.random()))
            mixed.append(replace(t, counts=rng.random() < 0.8))
        s = sim(mixed, edges, capacity)
        estimates: list[Any] = [(t.finish, t.reason, t.limited_by) for t in s.tasks.values()]
        if not s.finished:
            estimates.append((s.completion.quantiles, s.reason, s.limited_by))
        for quantiles, reason, limits in estimates:
            values = list(quantiles.values())
            assert (reason is not None) == all(v is None for v in values)
            assert bool(limits) == (None in values)
            missing += None in values
            assert all(0 < x.share <= 1 for x in limits)
    assert missing > 500


def test_input_order_is_irrelevant_and_the_seed_reproduces_everything() -> None:
    rng = random.Random(13)
    for _ in range(30):
        tasks, edges, capacity = stochastic(rng)
        first = sim(tasks, edges, capacity, seed=4)
        shuffled, edges2 = list(tasks), list(edges)
        rng.shuffle(shuffled)
        rng.shuffle(edges2)
        assert sim(shuffled, edges2, dict(reversed(capacity.items())), seed=4) == first
    law = [SimTask("A", "running", Exponential(5))]
    assert sim(law, seed=1) != sim(law, seed=2)


def test_a_change_elsewhere_does_not_reshuffle_an_unrelated_task() -> None:
    a = SimTask("A", "running", Exponential(5))
    alone, together = sim([a]), sim([a, SimTask("B", "running", Exponential(9))])
    assert alone.tasks["A"].finish == together.tasks["A"].finish


# --- known distributions ------------------------------------------------------------------------


def test_parallel_and_serial_exponentials_match_theory() -> None:
    law = Exponential(10.0)
    parallel = sim([SimTask(t, "running", law) for t in "ABC"], runs=40_000)
    # Maximum of three: F(x) = (1 - e^{-x/10})^3.
    for q, v in parallel.completion.quantiles.items():
        assert v == pytest.approx(-10 * math.log(1 - q ** (1 / 3)), rel=0.03)
    assert parallel.tasks["A"].criticality == pytest.approx(1 / 3, abs=0.02)
    chain = [SimTask("A", "running", law), SimTask("B", "pending", law)]
    serial = sim(chain, [("A", "B")], runs=40_000)
    # Sum of two (Erlang-2): median 1.6783 means. Adding the medians would give 1.386.
    assert serial.completion.quantiles[0.5] == pytest.approx(16.783, rel=0.03)
    p90_sum = 2 * -10 * math.log(0.1)
    assert serial.completion.quantiles[0.9] == pytest.approx(38.897, rel=0.03) and p90_sum > 46


def test_workflow_quantiles_cover_what_happens() -> None:
    """Forecast random workflows, then let them happen: P80 must hold about 80% of the time."""
    rng, world = random.Random(21), np.random.default_rng(22)
    hits = dict.fromkeys((0.1, 0.5, 0.8, 0.9), 0)
    rounds = 1500
    for i in range(rounds):
        case = random_case(rng)
        laws = {t: Exponential(s) for t, s in case["seconds"].items()}
        tasks = [
            SimTask(
                t,
                "running" if t in case["running"] else "pending",
                law,
                pool=case["pool_of"].get(t),
            )
            for t, law in laws.items()
        ]
        s = sim(tasks, case["edges"], case["capacity"], runs=400, seed=i, quantiles=tuple(hits))
        real = {t: float(world.exponential(law.mean)) for t, law in laws.items()}
        end = max(f for _, f in event_loop.run(**{**case, "seconds": real}).values())
        for q in hits:
            predicted = s.completion.quantiles[q]
            assert predicted is not None
            hits[q] += end <= predicted
    for q, n in hits.items():
        noise = 3.5 * math.sqrt(q * (1 - q) / rounds)
        assert n / rounds == pytest.approx(q, abs=noise + 0.005)


def test_bottleneck_ranking_prefers_the_likely_delay_over_the_longest_task() -> None:
    tasks = [
        running("long_but_free", 8),
        SimTask("gate", "running", Fixed(5)),
        pending("after", 6),
    ]
    s = sim(tasks, [("gate", "after")])
    assert [b.task_id for b in s.bottlenecks] == ["after", "gate"]
    assert s.tasks["long_but_free"].criticality == 0.0


def test_a_long_likely_delay_outranks_a_short_certain_one_and_a_failure_outranks_both() -> None:
    edges = [("long", "join"), ("short", "join")]
    tasks = [
        SimTask("long", "running", Exponential(50)),
        SimTask("short", "running", Exponential(10)),
        pending("join", 1),
    ]
    s = sim(tasks, edges, runs=2000)
    assert s.tasks["long"].criticality < s.tasks["join"].criticality == 1.0
    assert [b.task_id for b in s.bottlenecks] == ["long", "short", "join"]
    failed = sim([SimTask("short", "failed"), tasks[0], tasks[2]], edges)
    assert failed.bottlenecks[0].task_id == "short"


def test_causes_are_named_only_when_they_matter() -> None:
    rare = SimTask("A", "running", Tail(5, beyond=0.04))
    chain = [rare, pending("B", 1)]
    s = sim(chain, [("A", "B")], runs=2000)
    assert s.completion.support < 1 and s.limited_by == ()  # P50, P80 and P90 are all known
    s = sim([*chain, SimTask("C", "failed")], [("A", "B"), ("C", "B")], runs=2000)
    assert [x.task_id for x in s.limited_by] == ["C"]


def test_critical_path_changes_when_a_task_slows_down() -> None:
    edges = [("A", "C"), ("B", "D"), ("C", "end"), ("D", "end")]
    base = [running("A", 4), running("B", 7), pending("C", 2), pending("D", 2), pending("end", 1)]
    slower = [replace(base[0], duration=Fixed(12)), *base[1:]]
    assert sim(base, edges).critical_path == ("B", "D", "end")
    assert sim(slower, edges).critical_path == ("A", "C", "end")


def test_monotone_paths_have_consecutive_times() -> None:
    s = sim([running("A", 4), pending("B", 7), pending("C", 3)], [("A", "B"), ("B", "C")])
    for up, down in pairwise(s.critical_path):
        assert s.tasks[up].finish[0.5] == s.tasks[down].start[0.5]
    assert s.completion.quantiles[0.5] < NEVER


@dataclass(frozen=True)
class Uniform:
    """Draws through ``rng.random``, as the predictor's distributions do."""

    high: float

    def sample_remaining(self, size: int, rng: np.random.Generator) -> Any:
        return self.high * rng.random(size)


def test_simulated_quantiles_of_a_single_task_are_practically_exact() -> None:
    tasks = [SimTask(t, "running", Uniform(100)) for t in "AB"]
    s = sim([*tasks, pending("C", 1)], [("A", "C")], runs=2000, quantiles=(0.1, 0.5, 0.9))
    for q in (0.1, 0.5, 0.9):
        assert s.tasks["A"].finish[q] == pytest.approx(100 * q, abs=0.15)
        assert s.tasks["C"].start[q] == s.tasks["A"].finish[q]
    # Stratifying each task must not tie different tasks together: P(max <= x) = (x/100)^2.
    both = sim(tasks, runs=20_000).completion.quantiles[0.5]
    assert both == pytest.approx(100 * math.sqrt(0.5), abs=1)

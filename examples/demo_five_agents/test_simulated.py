"""The simulated scenario is deterministic and shows what its README says. No exact numbers of
the predictor are pinned here."""

from __future__ import annotations

import pytest
import simulated
from eta_workflow import Problem, Simulation


def test_output_is_reproducible_and_labelled(capsys: pytest.CaptureFixture[str]) -> None:
    simulated.main()
    first = capsys.readouterr().out
    simulated.main()
    assert capsys.readouterr().out == first and first.startswith("SIMULATED")


def test_scenario_covers_failure_rerun_and_a_changed_critical_path() -> None:
    def at(seconds: float, research: tuple[simulated.Status, float], code: float) -> Simulation:
        done: tuple[simulated.Status, float] = ("completed", 60)
        states = {"plan": done, "research": research, "code": ("running", code)}
        return simulated.look(seconds, states)  # type: ignore[arg-type]

    before = at(260, ("running", 200), 200)
    failed = at(340, ("failed", 280), 280)
    rerun = at(400, ("running", 0), 340)
    assert before.critical_path == ("code", "test", "review")
    assert failed.completion.quantiles[0.5] is None
    assert failed.tasks["write"].reason == Problem("blocked", "upstream_failed")
    assert failed.tasks["test"].finish[0.5] is not None
    assert rerun.critical_path == ("research", "write", "review")
    # A delayed start: the review begins only when both branches are done.
    start, write = before.tasks["review"].start[0.5], before.tasks["write"].finish[0.5]
    assert start is not None and write is not None and start >= write > 0

"""Randomised cases run through the Python engine, for the TypeScript port to reproduce.

Regenerate the committed file (from the repository root):

    PYTHONPATH=packages/predictor/src uv run --no-sync python \
        tests/fixtures/predictor/generate_differential.py

A larger or differently seeded run, not to be committed:

    ... generate_differential.py --seed 7 --worlds 4000 --out /tmp/differential.json
    DIFFERENTIAL_FIXTURE=/tmp/differential.json npm test -w @agent-eta/local-predictor

All histories are synthetic. Unlike golden.json, every output field is recorded. The same seed
gives the same inputs everywhere; the last digit of an expected value can differ between machines,
because numpy and the C maths library do.

Layout (positional, to keep the file small; see tests/differential.test.ts for the reader):

    row      id, target, duration, outcome, available_ms, stratum, category, provider, model,
             numeric, categorical, group
    context  target, as_of_ms, elapsed, stratum, category, provider, model, numeric,
             categorical, group, exclude_id
    want     reason, detail, cohort_level, seconds[], ess, n_completed, n_stopped, n_unfinished,
             n_groups, nearest_models, notes, levels[[level, nc, ns, nu, ess, share]]

Times are milliseconds relative to ``now_ms``. Numbers JSON cannot carry are strings.
"""

# ruff: noqa: RUF001 - look-alike characters are the point: they test string ordering.

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import warnings
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from eta_predictor import (
    METHOD,
    PREDICTOR_VERSION,
    History,
    Observation,
    PredictorConfig,
    TaskContext,
    forecast,
)

NOW = datetime(2026, 6, 1, 12, tzinfo=UTC)
NOW_MS = int(NOW.timestamp()) * 1000
SEED = 20261224
WORLDS = 72
CASES_PER_WORLD = 10
#: Above the default max_cohort_size, so that the default cap is exercised.
PROCEDURAL_ROWS = 5300
OUTCOMES = ("completed", "stopped", "open", "not-an-outcome")

#: Includes pairs that sort differently by locale or by UTF-16 code unit than by code point.
MODELS = [
    "alpha",
    "beta",
    "gamma",
    "delta",
    "",
    "a-10",
    "a-9",
    "B",
    "é",
    "é",
    "Ａ",
    "\U0001d504",
    "constructor",
    "__proto__",
]
ID_PREFIXES = ["o", "Z", "a", "é", "é", "Ａ", "\U0001d400", "__"]
NUMERIC_KEYS = ["input_tokens", "input_bytes", "constructor", "Ａ", "\U0001d504"]
CATEGORICAL_KEYS = ["tool_name", "harness", "__proto__", "Ａ", "\U0001d504"]
QUANTILES = [0.001, 0.01, 0.1, 0.2, 0.25, 0.5, 0.75, 0.8, 0.9, 0.95, 0.99, 0.999]
ODD_QUANTILES = [0.0, 1.0, 1.5, -0.1, math.nan]

Row = list[Any]


def number(value: Any) -> Any:
    """``value`` as JSON carries it: non-finite numbers become strings."""
    if isinstance(value, float) and not math.isfinite(value):
        return "NaN" if math.isnan(value) else ("Infinity" if value > 0 else "-Infinity")
    return value


def encode(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: encode(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [encode(v) for v in value]
    return number(value)


def moment(offset_ms: Any) -> datetime:
    """A missing or infinite time is a naive datetime here and NaN in TypeScript: both invalid."""
    if not isinstance(offset_ms, int | float) or not math.isfinite(offset_ms):
        return NOW.replace(tzinfo=None)
    return NOW + timedelta(milliseconds=offset_ms)


def observation(r: Row) -> Observation:
    return Observation(
        observation_id=r[0],
        target_type=r[1],
        duration_seconds=r[2],
        outcome=OUTCOMES[r[3]],  # type: ignore[arg-type]
        available_at=moment(r[4]),
        stratum=r[5],
        task_category=r[6],
        provider=r[7],
        model_id=r[8],
        numeric=r[9],
        categorical=r[10],
        group=r[11],
    )


def procedural(n: int) -> list[Row]:
    """A large history from integer arithmetic only; the TypeScript reader has the same formula."""
    models = ["alpha", "alpha", "alpha", "beta", "gamma", None]
    return [
        [
            f"p{i}",
            "agent_run",
            1 + (i * 7919 % 997) / 8,
            2 if i % 11 == 3 else 1 if i % 13 == 5 else 0,
            -(i * 104_729 % 100_003) * 60_000,
            "browser_observed",
            None if i % 7 == 6 else ("research" if i % 2 else "code"),
            "acme" if i % 5 else None,
            models[i % 6],
            {"input_tokens": i * 31 % 5003} if i % 4 else {},
            {"harness": "x" if i % 3 else "y"},
            f"g{i % 17}",
        ]
        for i in range(n)
    ]


class World:
    """One history with its own vocabulary, so that cohorts overlap often enough to matter."""

    def __init__(self, rng: random.Random, index: int) -> None:
        self.rng = rng
        kinds = ["tiny", "small", "medium", "medium", "ties", "twins", "session", "messy"]
        kinds.append("unfinished")
        self.kind = kinds[index % len(kinds)]
        self.models: list[str | None] = [*rng.sample(MODELS, rng.randint(1, 5)), None]
        self.providers = ["acme", "other", None]
        self.categories = ["research"] * 3 + ["code", None]
        self.strata = ["browser_observed"] * 16 + ["sdk_instrumented", None]
        self.targets = ["agent_run"] * 9 + ["model_call"]
        self.numeric_keys = rng.sample(NUMERIC_KEYS, rng.randint(0, 3))
        self.categorical_keys = rng.sample(CATEGORICAL_KEYS, rng.randint(0, 3))
        self.groups = ["s1", "s2", "s3", None]
        if self.kind in ("ties", "twins", "session", "unfinished"):
            self.providers = ["acme"]
            self.categories = ["research"]
            self.strata = ["browser_observed"]
            self.targets = ["agent_run"]
        self.rows = self._rows()

    def _size(self) -> int:
        sizes = {"tiny": (0, 7), "small": (8, 24), "medium": (35, 60), "twins": (10, 18)}
        return self.rng.randint(*sizes.get(self.kind, (15, 32)))

    def _duration(self) -> float:
        rng = self.rng
        if self.kind == "ties":
            return float(rng.choice([5, 10, 10, 20, 20, 30]))
        if self.kind == "messy" and rng.random() < 0.12:
            return rng.choice([0.0, -1.0, math.nan, math.inf, -math.inf, 1e-9, 1e12])
        return round(math.exp(rng.gauss(3, 1)), 2)

    def _outcomes(self) -> list[int]:
        """Indices into OUTCOMES, repeated by how often they should occur."""
        if self.kind == "unfinished":
            return [0, 0, 2, 2, 2]  # most never finished: the median is often unsupported
        return [0] * 14 + [1, 1, 2, 2] + ([3] if self.kind == "messy" else [])

    def _available(self) -> float:
        rng = self.rng
        if self.kind == "ties":
            return -rng.choice([60_000, 60_000, 120_000, 86_400_000])
        if rng.random() < 0.05:
            return rng.randint(0, 3_600_000)  # not yet known at the usual forecast time
        days = rng.choice([2, 2, 2, 20, 200])
        return -rng.randint(0, days * 86_400) * 1000 - rng.choice([0, 0, 1, 500])

    def _numeric(self) -> dict[str, float]:
        rng = self.rng
        out: dict[str, float] = {}
        for key in self.numeric_keys:
            if rng.random() < 0.75:
                out[key] = rng.randint(0, 200_000)
                if rng.random() < 0.15:
                    out[key] = rng.choice([0, -0.0, -3, math.nan, math.inf, 1e300, 0.5, 12.25])
        return out

    def _categorical(self) -> dict[str, str]:
        rng = self.rng
        return {
            k: rng.choice(["read", "bash", ""]) for k in self.categorical_keys if rng.random() < 0.7
        }

    def _rows(self) -> list[Row]:
        rng = self.rng
        n = self._size()
        rows = [
            [
                f"{rng.choice(ID_PREFIXES)}{i}",
                rng.choice(self.targets),
                self._duration(),
                rng.choice(self._outcomes()),
                self._available(),
                rng.choice(self.strata),
                rng.choice(self.categories),
                rng.choice(self.providers),
                rng.choice(self.models),
                self._numeric(),
                self._categorical(),
                rng.choice(self.groups),
            ]
            for i in range(n)
        ]
        if self.kind == "twins" and rows:
            # Two models with identical evidence: only their names can order them.
            twins = rng.sample(MODELS, 2)
            rows += [
                [f"{r[0]}t{m}", *r[1:8], twin, *r[9:]] for r in rows for m, twin in enumerate(twins)
            ]
        return rows

    def context(self) -> list[Any]:
        rng = self.rng
        like = rng.choice(self.rows) if self.rows else None

        def field(index: int, options: list[Any], unseen: str) -> Any:
            roll = rng.random()
            if like is not None and roll < 0.86:
                return like[index]
            return rng.choice(options) if roll < 0.92 else (None if roll < 0.97 else unseen)

        durations = [r[2] for r in self.rows if isinstance(r[2], float | int) and 0 < r[2] < 1e9]
        longest = max(durations, default=50.0)
        sample = rng.choice(durations) if durations else 10.0
        elapsed: Any = rng.choice(
            [0.0] * 12
            + [sample, sample * rng.random(), sample * rng.random(), round(rng.random() * 30, 2)]
            + [longest * 2, longest * 0.7, 1.0]
        )
        if rng.random() < 0.06:
            elapsed = rng.choice([None, None, math.nan, math.inf, -0.0, -1.0])
        times = [r[4] for r in self.rows] or [0]
        as_of: Any = rng.choice([0] * 9 + [rng.choice(times), rng.choice(times) - 1, 7_200_000])
        if rng.random() < 0.02:
            as_of = math.nan

        numeric = dict(like[9]) if like is not None and rng.random() < 0.6 else self._numeric()
        categorical = dict(like[10]) if like is not None else self._categorical()
        target = like[1] if like is not None and rng.random() < 0.9 else "agent_run"
        if rng.random() < 0.04:
            target = rng.choice([None, "never-seen"])
        exclude = None
        if rng.random() < 0.2:
            exclude = rng.choice([r[0] for r in self.rows] or ["absent"])
        return [
            target,
            as_of,
            elapsed,
            field(5, self.strata, "cli"),
            field(6, self.categories, "never-seen"),
            field(7, self.providers, "nobody"),
            field(8, self.models, "never-seen"),
            numeric,
            categorical,
            field(11, self.groups, "s9"),
            exclude,
        ]

    def settings(self) -> dict[str, Any]:
        rng = self.rng
        # Small histories rarely reach the default minimum, and then no number is compared.
        low = {"min_effective_sample_size": rng.choice([1.0, 2.0])} if rng.random() < 0.35 else {}
        if rng.random() < 0.45:
            return low
        choices: dict[str, list[Any]] = {
            "temperature": [0.25, 0.5, 2.0, 5.0, 0.001],
            "recency_half_life_days": [0.05, 1.0, 7.0, 365.0, 1e12],
            "shrinkage_strength": [0.0, 1.0, 3.0, 50.0],
            "min_effective_sample_size": [0.0, 1.0, 2.5, 3.0, 4.0, 8.0],
            "max_cohort_size": [0, 1, 5, 8, 20, -1],
            "nearest_models": [0, 1, 2, 10, -1],
            "min_model_observations": [0, 1, 2, 10],
            "relative_floor": [0.0, 0.25, 1.0],
            "small_sample_floor": [0.0, 1.0],
            "numeric_weight": [0.0, 0.5, 3.0],
            "category_weight": [0.0, 0.5, 4.0],
            "model_weight": [0.0, 3.0],
            "provider_weight": [0.0, 2.0],
            "categorical_weight": [0.0, 2.0],
            "max_numeric_distance": [0.5, 1.0, 10.0],
            "min_numeric_scale": [0.0, 1.0, 4.0],
            "pool_strata": [True],
        }
        names = rng.sample(list(choices), rng.choice([1, 1, 2, 3, 6]))
        out = {**low, **{name: rng.choice(choices[name]) for name in names}}
        if rng.random() < 0.01:
            out[rng.choice(["max_cohort_size", "nearest_models"])] = 2.5
        return out

    def quantiles(self) -> list[float]:
        rng = self.rng
        out = rng.sample(QUANTILES, rng.randint(1, 5))
        if rng.random() < 0.25:
            out.insert(rng.randrange(len(out) + 1), rng.choice(ODD_QUANTILES))
        if rng.random() < 0.1:
            out.append(out[0])
        if rng.random() < 0.2:
            n = rng.randint(1, 30)
            out.append(rng.randint(1, n) / (n + 1))  # a plotting position, or close to one
        return out


def expected(
    build: Callable[[], History], c: list[Any], cfg: dict[str, Any], qs: list[float]
) -> Any:
    try:
        context = TaskContext(
            target_type=c[0],
            as_of=moment(c[1]),
            elapsed_active_seconds=c[2],
            stratum=c[3],
            task_category=c[4],
            provider=c[5],
            model_id=c[6],
            numeric=c[7],
            categorical=c[8],
            group=c[9],
            exclude_id=c[10],
        )
        f = forecast(context, build(), PredictorConfig(**cfg))
        remaining = f.remaining(qs)
    except (ValueError, TypeError, ZeroDivisionError) as error:
        return {"error": type(error).__name__}
    assert (f.method, f.predictor_version) == (METHOD, PREDICTOR_VERSION)
    return [
        f.reason,
        f.detail,
        f.cohort_level,
        [remaining[q] for q in qs],
        f.effective_sample_size,
        f.n_completed,
        f.n_stopped,
        f.n_unfinished,
        f.n_groups,
        list(f.nearest_models),
        list(f.notes),
        [
            [
                e.level,
                e.n_completed,
                e.n_stopped,
                e.n_unfinished,
                e.effective_sample_size,
                e.share,
            ]
            for e in f.levels
        ],
    ]


def make_case(
    history: int, rows: list[Row], c: list[Any], cfg: dict[str, Any], qs: list[float]
) -> Any:
    def build() -> History:
        return History([observation(r) for r in rows])

    return {"h": history, "c": c, "cfg": cfg, "q": qs, "want": expected(build, c, cfg, qs)}


def procedural_cases(history: int, rows: list[Row]) -> list[Any]:
    def c(**kw: Any) -> list[Any]:
        values: dict[str, Any] = {
            "target": "agent_run",
            "as_of": 0,
            "elapsed": 0.0,
            "stratum": "browser_observed",
            "category": "research",
            "provider": "acme",
            "model": "alpha",
            "numeric": {"input_tokens": 1500},
            "categorical": {"harness": "x"},
            "group": "g3",
            "exclude": None,
        }
        assert kw.keys() <= values.keys()
        return list({**values, **kw}.values())

    qs = [0.1, 0.5, 0.9, 0.999]
    variants: list[tuple[list[Any], dict[str, Any]]] = [
        (c(), {}),
        (c(elapsed=60.0), {}),
        (c(model="never-seen", provider="nobody", group=None), {}),
        (c(model=None, category=None, group=None, numeric={}), {}),
        (c(elapsed=124.0), {"max_cohort_size": 200}),
        (c(exclude="p0"), {"max_cohort_size": 100_000, "min_model_observations": 200}),
    ]
    return [make_case(history, rows, context, cfg, qs) for context, cfg in variants]


def neighbour_without_speed(history: int) -> tuple[list[Row], list[Any]]:
    """shrinkage_strength 0 with a neighbour of unmeasured speed: the engine divides 0 by 0."""
    rows = [
        [
            f"n{i}",
            "agent_run",
            10 + i,
            0,
            -60_000,
            "browser_observed",
            None,
            None,
            "beta",
            {"input_tokens": 100},
            {},
            None,
        ]
        for i in range(8)
    ]
    c = [
        "agent_run",
        0,
        0.0,
        "browser_observed",
        None,
        None,
        "new",
        {"input_tokens": 100},
        {},
        None,
        None,
    ]
    return rows, [make_case(history, rows, c, {"shrinkage_strength": 0.0}, [0.5])]


def tied_neighbours(history: int) -> tuple[list[Row], list[Any]]:
    """Two models exactly as close in real arithmetic: the own median is the mean of their two
    log durations. Which one Python picks is decided by the last bit of each logarithm, and
    JavaScript's own ``Math.log`` rounds 20.99 differently from the C library."""
    runs = [("own", 20.99), ("own", 34.34), ("a", 34.34), ("b", 20.99)]
    rows = [
        [
            f"t{i}",
            "agent_run",
            seconds,
            0,
            -60_000,
            "browser_observed",
            None,
            None,
            model,
            {},
            {},
            None,
        ]
        for i, (model, seconds) in enumerate(runs)
    ]
    c = ["agent_run", 0, 0.0, "browser_observed", None, None, "own", {}, {}, None, None]
    settings = {
        "nearest_models": 1,
        "min_model_observations": 1,
        "min_effective_sample_size": 1.0,
    }
    return rows, [make_case(history, rows, c, settings, [0.5])]


def special_cases(history: int, rows: list[Row]) -> list[Any]:
    """Inputs the engine must refuse with an error rather than forecast."""
    base = ["agent_run", 0, 0.0, "browser_observed", None, None, None, {}, {}, None, None]
    return [
        make_case(history, rows, base, {}, [0.5]),
        make_case(history, rows, [None, *base[1:]], {}, [0.5]),
        make_case(history, rows, [*base[:2], -1.0, *base[3:]], {}, [0.5]),
    ]


def document(seed: int, worlds: int, per_world: int) -> dict[str, Any]:
    rng = random.Random(seed)
    histories: list[Any] = []
    cases: list[Any] = []
    for index in range(worlds):
        world = World(rng, index)
        histories.append(world.rows)
        cases += [
            make_case(index, world.rows, world.context(), world.settings(), world.quantiles())
            for _ in range(per_world)
        ]
    histories.append({"procedural": PROCEDURAL_ROWS})
    cases += procedural_cases(len(histories) - 1, procedural(PROCEDURAL_ROWS))
    duplicated = procedural(8)
    histories.append([*duplicated, duplicated[0]])
    cases += special_cases(len(histories) - 1, histories[-1])
    neighbours, refused = neighbour_without_speed(len(histories))
    histories.append(neighbours)
    cases += refused
    ties, tied = tied_neighbours(len(histories))
    histories.append(ties)
    cases += tied
    return {
        "format_version": 1,
        "method": METHOD,
        "predictor_version": PREDICTOR_VERSION,
        "seed": seed,
        "now_ms": NOW_MS,
        "histories": histories,
        "cases": cases,
    }


def check_coverage(doc: dict[str, Any]) -> Counter[str]:
    """Every path of the algorithm must be among the cases, or the comparison proves little."""
    seen: Counter[str] = Counter()
    for case in doc["cases"]:
        want = case["want"]
        if isinstance(want, dict):
            seen[f"error={want['error']}"] += 1
            continue
        seen[f"detail={want[1]}"] += 1
        seen[f"level={want[2]}"] += 1
        seen.update(f"note={n}" for n in want[10])
        if want[9]:
            seen["with nearest models"] += 1
        if want[1] is None and any(s is None for s in want[3]):
            seen["forecast with unsupported quantiles"] += 1
    needed = [
        *(
            f"detail={d}"
            for d in (
                None,
                "target_type_unknown",
                "elapsed_unknown",
                "no_comparable_history",
                "no_completed_history",
                "effective_sample_size_below_minimum",
                "elapsed_exceeds_supported_history",
                "median_beyond_supported_history",
            )
        ),
        *(
            f"level={name}"
            for name in (
                "same_group",
                "exact_model",
                "provider_task",
                "nearest_model",
                "task_category",
                "target_type",
                "global",
            )
        ),
        "error=ValueError",
        "error=TypeError",
        "error=ZeroDivisionError",
        "with nearest models",
        "forecast with unsupported quantiles",
    ]
    missing = [name for name in needed if not seen[name]]
    assert not missing, f"paths not covered: {missing}"
    return seen


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--worlds", type=int, default=WORLDS)
    parser.add_argument("--per-world", type=int, default=CASES_PER_WORLD)
    parser.add_argument("--out", type=Path, default=Path(__file__).with_name("differential.json"))
    args = parser.parse_args()
    warnings.filterwarnings("ignore", category=RuntimeWarning)  # deliberate over- and underflow

    doc = document(args.seed, args.worlds, args.per_world)
    seen = check_coverage(doc)

    def lines(items: list[Any]) -> str:
        return ",\n".join(
            json.dumps(encode(item), separators=(",", ":"), allow_nan=False) for item in items
        )

    head = ",".join(
        f"{json.dumps(k)}:{json.dumps(v)}"
        for k, v in doc.items()
        if k not in ("histories", "cases")
    )
    args.out.write_text(
        f'{{{head},\n"histories":[\n{lines(doc["histories"])}\n],\n'
        f'"cases":[\n{lines(doc["cases"])}\n]}}\n',
        encoding="utf-8",
    )
    print(f"{len(doc['cases'])} cases, {args.out.stat().st_size} bytes -> {args.out}")
    for name, count in sorted(seen.items()):
        print(f"  {count:6}  {name}", file=sys.stderr)


if __name__ == "__main__":
    main()

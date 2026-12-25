"""Straight-line, stdlib-only reading of docs/predictor.md, written independently of the engine.

It exists to check the golden cases: both implementations must agree on every one of them. It is
also the closest thing to a porting guide for the TypeScript predictor.
"""

from __future__ import annotations

import math
from datetime import datetime
from statistics import median
from typing import Any

Row = dict[str, Any]


def _t(text: str) -> float:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def _log(value: float | None) -> float | None:
    return None if value is None or value < 0 else math.log1p(value)


def _abstain(reason: str, detail: str) -> dict[str, Any]:
    return {"reason": reason, "detail": detail, "cohort_level": None, "remaining": None}


def reference_forecast(case: dict[str, Any]) -> dict[str, Any]:
    cfg, ctx, qs = case["config"], case["context"], case["quantiles"]
    if ctx["target_type"] is None:
        return _abstain("unknown", "target_type_unknown")
    if ctx["elapsed_active_seconds"] is None:
        return _abstain("unknown", "elapsed_unknown")
    now, elapsed = _t(ctx["as_of"]), ctx["elapsed_active_seconds"]

    pool = [
        r
        for r in case["history"]
        if r["duration_seconds"] > 0
        and r["target_type"] == ctx["target_type"]
        and r["observation_id"] != ctx["exclude_id"]
        and _t(r["available_at"]) <= now
    ]
    pool.sort(key=lambda r: (_t(r["available_at"]), r["observation_id"]))

    def same(r: Row, *names: str) -> bool:
        return all(ctx[n] is not None and r[n] == ctx[n] for n in names)

    # 1. cohorts, most specific first
    levels: list[tuple[str, list[Row]]] = []
    by_speed = False
    stratum = [r for r in pool if same(r, "stratum")]
    scope = [r for r in stratum if ctx["task_category"] is None or same(r, "task_category")]
    if ctx["stratum"] is not None:
        if ctx["group"] is not None:
            levels.append(("same_group", [r for r in scope if same(r, "group")]))
        if ctx["model_id"] is not None:
            levels.append(
                (
                    "exact_model",
                    [
                        r
                        for r in scope
                        if same(r, "model_id")
                        and (
                            ctx["provider"] is None
                            or r["provider"] is None
                            or r["provider"] == ctx["provider"]
                        )
                    ],
                )
            )
        if ctx["provider"] is not None:
            levels.append(("provider_task", [r for r in scope if same(r, "provider")]))
        near, by_speed = _nearest(ctx, scope, cfg)
        if near:
            levels.append(("nearest_model", [r for r in scope if r["model_id"] in near]))
        elif ctx["task_category"] is not None:
            levels.append(("task_category", scope))
        levels.append(("target_type", stratum))
    if cfg["pool_strata"]:
        levels.append(("global", pool))
    levels = [(name, rows[-cfg["max_cohort_size"] :]) for name, rows in levels if rows]
    if not levels:
        return _abstain("insufficient_history", "no_comparable_history")

    # 2. similarity weights
    scales: dict[str, float] = {}
    for key in ctx["numeric"]:
        known = [x for r in levels[-1][1] if (x := _log(r["numeric"].get(key))) is not None]
        mean = sum(known) / len(known) if known else 0.0
        spread = math.sqrt(sum((x - mean) ** 2 for x in known) / len(known)) if known else 0.0
        scales[key] = max(cfg["min_numeric_scale"], spread)

    def weight(r: Row) -> float:
        distance = 0.0
        if scales:
            total = 0.0
            for key, scale in scales.items():
                mine, theirs = _log(ctx["numeric"][key]), _log(r["numeric"].get(key))
                assert mine is not None
                gap = cfg["max_numeric_distance"]
                if theirs is not None:
                    gap = min(gap, abs(theirs - mine) / scale)
                total += gap**2
            distance += cfg["numeric_weight"] * math.sqrt(total / len(scales))
        for name, w in (
            ("task_category", cfg["category_weight"]),
            ("model_id", cfg["model_weight"]),
            ("provider", cfg["provider_weight"]),
        ):
            if ctx[name] is not None and r[name] != ctx[name]:
                distance += w
        for key, value in ctx["categorical"].items():
            if r["categorical"].get(key) != value:
                distance += cfg["categorical_weight"]
        age = max(0.0, now - _t(r["available_at"])) / 86400
        return float(
            math.exp(-distance / cfg["temperature"]) * 0.5 ** (age / cfg["recency_half_life_days"])
        )

    # 3. product-limit estimate per level: {id: (duration, weight, mass)} and the unresolved tail
    fitted = []
    for name, rows in levels:
        weighted = sorted(
            (
                (
                    r["duration_seconds"],
                    ("completed", "stopped", "open").index(r["outcome"]),
                    weight(r),
                    r,
                )
                for r in rows
            ),
            key=lambda x: (x[0], x[1]),
        )
        weighted = [x for x in weighted if x[2] > 0]
        if not any(kind == 0 for _, kind, _, _ in weighted):
            continue
        survival, done = 1.0, {}
        for i, (seconds, kind, w, r) in enumerate(weighted):
            if kind == 2:
                continue
            hazard = w / sum(x[2] for x in weighted[i:])
            if kind == 0:
                done[r["observation_id"]] = (seconds, w, survival * hazard)
            survival *= 1 - hazard
        fitted.append((name, done, survival))
    if not fitted:
        return _abstain("insufficient_history", "no_completed_history")

    def ess(values: list[float]) -> float:
        total = sum(values)
        return total * total / sum(v * v for v in values) if values else 0.0

    # 4. keep what outlasted `e` in every level, then share out between the levels
    def pool_after(
        e: float,
    ) -> tuple[list[tuple[str, float]], list[tuple[float, float]], float]:
        alive = []
        for name, done, survival in fitted:
            kept = {o: x for o, x in done.items() if x[0] > e}
            if kept:
                relevant = sum(m for _, _, m in kept.values()) + survival
                size = ess([w for _, w, _ in kept.values()])
                alive.append((name, size, kept, survival / relevant, relevant))
        mass: dict[str, float] = {}
        seconds_of: dict[str, float] = {}
        tail, left = 0.0, 1.0
        for i, (name, size, kept, survival, relevant) in enumerate(alive):
            evidence = size
            if name == "nearest_model" and not by_speed:
                evidence = min(evidence, cfg["shrinkage_strength"])
            keep = evidence / (evidence + cfg["shrinkage_strength"]) if evidence > 0 else 0.5
            if i == len(alive) - 1:
                keep = 1.0
            for oid, (seconds, _, m) in kept.items():
                seconds_of[oid] = seconds
                mass[oid] = mass.get(oid, 0.0) + left * keep * m / relevant
            tail += left * keep * survival
            left *= 1 - keep
        points = sorted((seconds_of[o], m) for o, m in mass.items())
        return [(name, size) for name, size, _, _, _ in alive], points, tail

    # 5. enough evidence before and after conditioning?
    if ess([m for _, m in pool_after(0.0)[1]]) < cfg["min_effective_sample_size"] - 1e-9:
        return _abstain("insufficient_history", "effective_sample_size_below_minimum")
    sizes, points, tail = pool_after(elapsed)
    n = ess([m for _, m in points])
    if n < cfg["min_effective_sample_size"] - 1e-9:
        return _abstain("insufficient_history", "elapsed_exceeds_supported_history")
    total = sum(m for _, m in points) + tail

    # 6. quantiles at expected-coverage positions, with floors
    positions, cumulative = [], 0.0
    for _, m in points:
        positions.append(((cumulative + m / total / 2) * n + 0.5) / (n + 1))
        cumulative += m / total

    def raw(q: float) -> float | None:
        if q < positions[0] - 1e-9 or q > positions[-1] + 1e-9:
            return None
        if q <= positions[0]:
            return float(points[0][0] - elapsed)
        for j in range(1, len(points)):
            if q <= positions[j]:
                share = (q - positions[j - 1]) / (positions[j] - positions[j - 1])
                low, high = points[j - 1][0], points[j][0]
                return float(low + share * (high - low) - elapsed)
        return float(points[-1][0] - elapsed)

    middle = raw(0.5)
    if middle is None:
        return _abstain("insufficient_history", "median_beyond_supported_history")
    sigma = max(cfg["relative_floor"], cfg["small_sample_floor"] / math.sqrt(max(n, 1.0)))
    remaining: dict[str, float | None] = {}
    for q in qs:
        value = raw(q)
        if value is not None:
            z = math.log(q / (1 - q)) / 1.702
            if q >= 0.5:
                value = max(value, middle + (middle + elapsed) * math.expm1(sigma * z))
            else:
                value = min(value, middle * math.exp(sigma * z))
        remaining[str(q)] = value
    enough = [name for name, size in sizes if size >= cfg["min_effective_sample_size"] - 1e-9]
    return {
        "reason": None,
        "detail": None,
        "cohort_level": enough[0] if enough else sizes[-1][0],
        "effective_sample_size": n,
        "remaining": remaining,
    }


def _nearest(ctx: Row, scope: list[Row], cfg: Row) -> tuple[list[str], bool]:
    """Neighbour models, and whether this model's own speed was measured."""

    def profile(model: str) -> tuple[int, float, dict[str, float | None]] | None:
        rows = [r for r in scope if r["model_id"] == model][-200:]
        done = [math.log(r["duration_seconds"]) for r in rows if r["outcome"] == "completed"]
        if len(done) < cfg["min_model_observations"]:
            return None
        features: dict[str, float | None] = {}
        for key in ctx["numeric"]:
            known = [x for r in rows if (x := _log(r["numeric"].get(key))) is not None]
            features[key] = median(known) if known else None
        return len(done), median(done), features

    own = profile(ctx["model_id"]) if ctx["model_id"] is not None else None
    ranked = []
    for model in sorted({r["model_id"] for r in scope if r["model_id"] is not None}):
        p = profile(model)
        if model == ctx["model_id"] or p is None:
            continue
        gaps: list[float | None] = []
        for key, theirs in p[2].items():
            mine = _log(ctx["numeric"][key])
            assert mine is not None
            gaps.append(None if theirs is None else abs(mine - theirs))
        if own is not None:
            gaps.append(abs(own[1] - p[1]))
        if any(g is not None for g in gaps):
            cap = cfg["max_numeric_distance"]
            ranked.append((sum(cap if g is None else min(cap, g) for g in gaps) / len(gaps), model))
    return [m for _, m in sorted(ranked)[: cfg["nearest_models"]]], own is not None

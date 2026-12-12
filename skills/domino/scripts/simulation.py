"""Seeded discrete-event queue simulation and critical-path reporting."""
from __future__ import annotations

import heapq
import itertools
import math
import random
import statistics
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

INTAKE_COORDINATORS = "intake_coordinators"
INTERPRETERS = "interpreters"
IMAGING_UPLOADERS = "imaging_uploaders"

DEFAULT_RESOURCE_POOLS: Dict[str, int] = {
    INTAKE_COORDINATORS: 1,
    INTERPRETERS: 1,
    IMAGING_UPLOADERS: 1,
}

POOL_LABELS: Dict[str, str] = {
    INTAKE_COORDINATORS: "intake coordinators",
    INTERPRETERS: "interpreters",
    IMAGING_UPLOADERS: "imaging uploaders",
}

POOL_ALIASES: Dict[str, str] = {
    "intake_coordinator": INTAKE_COORDINATORS,
    "intake_coordinators": INTAKE_COORDINATORS,
    "coordinator": INTAKE_COORDINATORS,
    "coordinators": INTAKE_COORDINATORS,
    "intake": INTAKE_COORDINATORS,
    "interpreter": INTERPRETERS,
    "interpreters": INTERPRETERS,
    "imaging_uploader": IMAGING_UPLOADERS,
    "imaging_uploaders": IMAGING_UPLOADERS,
    "imaging": IMAGING_UPLOADERS,
    "uploader": IMAGING_UPLOADERS,
    "uploaders": IMAGING_UPLOADERS,
}

DEFAULT_REPLICATIONS = 100
DEFAULT_SEED = 42
EPSILON = 1e-9


@dataclass(frozen=True)
class UncertaintyInterval:
    """Explicit inclusive uncertainty interval with an optional point estimate."""

    low: float
    high: float
    point: Optional[float] = None
    unit: str = "min"

    def __post_init__(self) -> None:
        low = _nonnegative_float(self.low, "low")
        high = _nonnegative_float(self.high, "high")
        point = None if self.point is None else _nonnegative_float(self.point, "point")
        if low > high:
            raise ValueError(f"Uncertainty interval low ({low}) exceeds high ({high})")
        if point is not None and not (low <= point <= high):
            raise ValueError(f"Point estimate {point} outside uncertainty interval [{low}, {high}]")
        object.__setattr__(self, "low", low)
        object.__setattr__(self, "high", high)
        object.__setattr__(self, "point", point)

    @property
    def point_estimate(self) -> float:
        if self.point is not None:
            return self.point
        return (self.low + self.high) / 2.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "low": self.low,
            "point": self.point_estimate,
            "high": self.high,
            "unit": self.unit,
        }


@dataclass(frozen=True)
class QueueTask:
    id: str
    label: str
    duration_min: UncertaintyInterval
    deps: Tuple[str, ...] = ()
    pool: str = INTAKE_COORDINATORS
    done: bool = False


@dataclass(frozen=True)
class CriticalPathTask:
    id: str
    label: str
    duration_min: UncertaintyInterval
    earliest_start_min: float
    earliest_finish_min: float
    latest_start_min: float
    latest_finish_min: float
    slack_min: float
    critical: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "duration_min": self.duration_min.to_dict(),
            "earliest_start_min": self.earliest_start_min,
            "earliest_finish_min": self.earliest_finish_min,
            "latest_start_min": self.latest_start_min,
            "latest_finish_min": self.latest_finish_min,
            "slack_min": self.slack_min,
            "critical": self.critical,
        }


@dataclass(frozen=True)
class CriticalPathReport:
    total_duration_min: float
    total_duration_interval_min: UncertaintyInterval
    critical_path: List[str]
    tasks: List[CriticalPathTask]
    scenario_total_duration_min: Dict[str, float]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_duration_min": self.total_duration_min,
            "total_duration_interval_min": self.total_duration_interval_min.to_dict(),
            "critical_path": list(self.critical_path),
            "critical_tasks": [t.id for t in self.tasks if t.critical],
            "scenario_total_duration_min": dict(self.scenario_total_duration_min),
            "tasks": [t.to_dict() for t in self.tasks],
            "uncertainty_intervals": {
                "total_duration_min": self.total_duration_interval_min.to_dict(),
                "per_task_duration_min": {t.id: t.duration_min.to_dict() for t in self.tasks},
            },
        }


def _nonnegative_float(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number, not boolean")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number; got {value!r}") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite; got {value!r}")
    if result < 0:
        raise ValueError(f"{name} must be non-negative; got {value!r}")
    return result


def _first(mapping: Mapping[str, Any], keys: Sequence[str]) -> Any:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def _interval_from_raw(raw: Any, name: str) -> UncertaintyInterval:
    if raw is None:
        raise ValueError(f"{name} is required")
    point: Any = None
    if isinstance(raw, Mapping):
        low = _first(raw, ("low", "min", "duration_min_low", "duration_low"))
        high = _first(raw, ("high", "max", "duration_min_high", "duration_high"))
        point = _first(raw, ("point", "most_likely", "mode", "expected", "value", "median"))
        if low is None and high is None:
            if point is None:
                raise ValueError(f"{name} interval requires low/high bounds")
            low = high = point
        elif low is None:
            low = point if point is not None else high
        elif high is None:
            high = point if point is not None else low
    elif isinstance(raw, (list, tuple)):
        if len(raw) == 2:
            low, high = raw
        elif len(raw) == 3:
            low, point, high = raw
        else:
            raise ValueError(f"{name} interval list must have [low, high] or [low, point, high]")
    else:
        low = high = raw
        point = raw
    low_f = _nonnegative_float(low, f"{name}.low")
    high_f = _nonnegative_float(high, f"{name}.high")
    point_f = None if point is None else _nonnegative_float(point, f"{name}.point")
    if low_f > high_f:
        raise ValueError(f"{name} interval low ({low_f}) exceeds high ({high_f})")
    if point_f is not None and not (low_f <= point_f <= high_f):
        raise ValueError(f"{name} point ({point_f}) outside interval [{low_f}, {high_f}]")
    return UncertaintyInterval(low=low_f, high=high_f, point=point_f, unit="min")


def duration_interval_from_task(task: Mapping[str, Any]) -> UncertaintyInterval:
    """Parse per-task duration in minutes with explicit optional uncertainty interval."""
    raw: Any = task.get("duration_min")
    if raw is None:
        raw = task.get("duration")
    if raw is None:
        raw = task.get("duration_interval_min")
    if raw is None:
        raw = task.get("duration_interval")
    override = _first(task, ("duration_interval_min", "duration_min_interval", "uncertainty_interval", "duration_range_min"))
    if override is not None:
        raw = override
    if raw is None:
        raise ValueError("duration_min is required")
    return _interval_from_raw(raw, name="duration_min")


def format_duration_min(task: Mapping[str, Any]) -> str:
    interval = duration_interval_from_task(task)
    if interval.low == interval.high:
        return _fmt(interval.low)
    return f"[{_fmt(interval.low)}, {_fmt(interval.high)}]"


def _normalize_pool_name(value: Any) -> str:
    if value is None or value == "":
        return INTAKE_COORDINATORS
    name = str(value).strip().lower().replace("-", "_").replace(" ", "_")
    return POOL_ALIASES.get(name, name)


def _normalize_tasks(tasks: Sequence[Mapping[str, Any]]) -> List[QueueTask]:
    normalized: List[QueueTask] = []
    seen: set[str] = set()
    for index, raw in enumerate(tasks):
        task_id = str(raw.get("id") or raw.get("task_id") or "").strip()
        if not task_id:
            raise ValueError(f"Task at index {index} requires a non-empty id")
        if task_id in seen:
            raise ValueError(f"Duplicate task id: {task_id}")
        seen.add(task_id)
        label = str(raw.get("label") or raw.get("name") or task_id)
        duration = duration_interval_from_task(raw)
        deps_raw = raw.get("deps", raw.get("dependencies", []))
        if deps_raw is None:
            deps_raw = []
        if isinstance(deps_raw, str):
            deps_raw = [deps_raw]
        deps = tuple(str(d).strip() for d in deps_raw)
        pool = _normalize_pool_name(_first(raw, ("resource_pool", "pool", "resource", "resource_name")))
        done = bool(raw.get("done", raw.get("completed", False)))
        normalized.append(QueueTask(id=task_id, label=label, duration_min=duration, deps=deps, pool=pool, done=done))
    ids = {t.id for t in normalized}
    for task in normalized:
        for dep in task.deps:
            if dep == task.id:
                raise ValueError(f"Cycle rejected in WorkflowDAG: {task.id} -> {task.id}")
            if dep not in ids:
                raise ValueError(f"Task {task.id} depends on unknown task {dep!r}")
    return normalized


def _topological_order(tasks: Sequence[QueueTask]) -> List[str]:
    ids = sorted(t.id for t in tasks)
    indegree: Dict[str, int] = {tid: 0 for tid in ids}
    dependents: Dict[str, List[str]] = {tid: [] for tid in ids}
    for task in tasks:
        indegree[task.id] = len(task.deps)
        for dep in task.deps:
            dependents[dep].append(task.id)
    ready = sorted(tid for tid, degree in indegree.items() if degree == 0)
    order: List[str] = []
    while ready:
        tid = ready.pop(0)
        order.append(tid)
        for v in sorted(dependents[tid]):
            indegree[v] -= 1
            if indegree[v] == 0:
                ready.append(v)
        ready.sort()
    if len(order) != len(tasks):
        raise ValueError("Cycle rejected in WorkflowDAG: cycle detected in task dependencies")
    return order


@dataclass
class _CPMInternal:
    total_duration_min: float
    critical_path: List[str]
    earliest_start_min: Dict[str, float]
    earliest_finish_min: Dict[str, float]
    latest_start_min: Dict[str, float]
    latest_finish_min: Dict[str, float]
    slack_min: Dict[str, float]
    critical: Dict[str, bool]


def _cpm_core(tasks: Sequence[QueueTask], durations: Mapping[str, float]) -> _CPMInternal:
    topo = _topological_order(tasks)
    deps = {t.id: tuple(t.deps) for t in tasks}
    dependents: Dict[str, List[str]] = {t.id: [] for t in tasks}
    for task in tasks:
        for dep in task.deps:
            dependents[dep].append(task.id)

    es: Dict[str, float] = {}
    ef: Dict[str, float] = {}
    for tid in topo:
        es[tid] = max((ef[d] for d in deps[tid]), default=0.0)
        ef[tid] = es[tid] + durations[tid]
    total = max(ef.values(), default=0.0)

    ls: Dict[str, float] = {}
    lf: Dict[str, float] = {}
    for tid in reversed(topo):
        lf[tid] = min((ls[v] for v in dependents[tid]), default=total)
        ls[tid] = lf[tid] - durations[tid]

    slack: Dict[str, float] = {}
    for tid in topo:
        slack_value = ls[tid] - es[tid]
        if abs(slack_value) <= EPSILON:
            slack_value = 0.0
        slack[tid] = slack_value
    critical = {tid: abs(slack[tid]) <= EPSILON for tid in topo}

    chain: List[str] = []
    if topo:
        end_candidates = [tid for tid in topo if abs(ef[tid] - total) <= EPSILON]
        current = sorted(end_candidates or topo)[0]
        chain.append(current)
        while True:
            predecessors = [
                d
                for d in deps[current]
                if critical.get(d, False) and abs(ef[d] - es[current]) <= EPSILON
            ]
            if not predecessors:
                break
            current = sorted(predecessors)[0]
            chain.append(current)
        chain.reverse()

    return _CPMInternal(
        total_duration_min=total,
        critical_path=chain,
        earliest_start_min=es,
        earliest_finish_min=ef,
        latest_start_min=ls,
        latest_finish_min=lf,
        slack_min=slack,
        critical=critical,
    )


def compute_critical_path(tasks: Sequence[Mapping[str, Any]]) -> CriticalPathReport:
    """Critical-path method (CPM) over a task DAG with explicit duration uncertainty intervals."""
    normalized = _normalize_tasks(tasks)
    point_durations = {t.id: t.duration_min.point_estimate for t in normalized}
    low_durations = {t.id: t.duration_min.low for t in normalized}
    high_durations = {t.id: t.duration_min.high for t in normalized}

    point = _cpm_core(normalized, point_durations)
    low = _cpm_core(normalized, low_durations)
    high = _cpm_core(normalized, high_durations)

    low_total = min(low.total_duration_min, point.total_duration_min)
    high_total = max(high.total_duration_min, point.total_duration_min)
    total_interval = UncertaintyInterval(low=low_total, high=high_total, point=point.total_duration_min, unit="min")

    schedule: List[CriticalPathTask] = []
    by_id = {t.id: t for t in normalized}
    for tid in _topological_order(normalized):
        schedule.append(
            CriticalPathTask(
                id=tid,
                label=by_id[tid].label,
                duration_min=by_id[tid].duration_min,
                earliest_start_min=point.earliest_start_min[tid],
                earliest_finish_min=point.earliest_finish_min[tid],
                latest_start_min=point.latest_start_min[tid],
                latest_finish_min=point.latest_finish_min[tid],
                slack_min=point.slack_min[tid],
                critical=point.critical[tid],
            )
        )

    return CriticalPathReport(
        total_duration_min=point.total_duration_min,
        total_duration_interval_min=total_interval,
        critical_path=list(point.critical_path),
        tasks=schedule,
        scenario_total_duration_min={
            "low": low_total,
            "point": point.total_duration_min,
            "high": high_total,
        },
    )


def _normalize_resource_pools(
    raw: Any,
    tasks: Sequence[QueueTask],
) -> Dict[str, int]:
    pools: Dict[str, int] = dict(DEFAULT_RESOURCE_POOLS)
    if raw:
        if isinstance(raw, Mapping):
            for name, value in raw.items():
                pool_name = _normalize_pool_name(name)
                if isinstance(value, Mapping):
                    capacity_raw = _first(value, ("capacity", "staff", "size", "workers", "num"))
                else:
                    capacity_raw = value
                if capacity_raw is None:
                    capacity_raw = 1
                pools[pool_name] = _capacity(capacity_raw, pool_name)
        elif isinstance(raw, (list, tuple)):
            for item in raw:
                if not isinstance(item, Mapping):
                    raise ValueError("resource_pools list entries must be mappings with name/capacity")
                pool_name = _normalize_pool_name(_first(item, ("name", "id", "resource_pool", "pool")))
                capacity_raw = _first(item, ("capacity", "staff", "size", "workers", "num"))
                if capacity_raw is None:
                    capacity_raw = 1
                pools[pool_name] = _capacity(capacity_raw, pool_name)
        else:
            raise ValueError("resource_pools must be a mapping or list of mappings")

    referenced = {t.pool for t in tasks}
    for pool_name in sorted(referenced - set(pools)):
        known = ", ".join(sorted(pools))
        raise ValueError(f"Unknown resource pool {pool_name!r}; declared pools: {known}")
    return pools


def _capacity(value: Any, pool_name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"Capacity for pool {pool_name!r} must be an integer >= 1")
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Capacity for pool {pool_name!r} must be an integer >= 1; got {value!r}") from exc
    if result < 1 or (isinstance(value, float) and value != result) or (isinstance(value, str) and value.strip() != str(result)):
        raise ValueError(f"Capacity for pool {pool_name!r} must be an integer >= 1; got {value!r}")
    return result


def _sample_duration(interval: UncertaintyInterval, rng: random.Random) -> float:
    if interval.low == interval.high:
        return interval.low
    return rng.uniform(interval.low, interval.high)


def _run_replication(
    tasks: Sequence[QueueTask],
    durations: Mapping[str, float],
    pool_capacity: Mapping[str, int],
) -> Dict[str, Any]:
    ids = sorted(t.id for t in tasks)
    n = len(ids)
    pools = {pool: 0.0 for pool in pool_capacity}
    if n == 0:
        return {"makespan_min": 0.0, "wait_min": {}, "start_min": {}, "finish_min": {}, "pool_busy_min": pools}

    task_by_id = {t.id: t for t in tasks}
    deps = {tid: tuple(task_by_id[tid].deps) for tid in ids}
    dependents: Dict[str, List[str]] = {tid: [] for tid in ids}
    for tid in ids:
        for dep in deps[tid]:
            dependents[dep].append(tid)

    indegree = {tid: len(deps[tid]) for tid in ids}
    ready_since = {tid: 0.0 for tid in ids}
    ready = [tid for tid in ids if indegree[tid] == 0]
    pool_free: Dict[str, int] = dict(pool_capacity)
    pool_busy: Dict[str, float] = {pool: 0.0 for pool in pool_capacity}
    wait: Dict[str, float] = {}
    start: Dict[str, float] = {}
    finish: Dict[str, float] = {}
    events: List[Tuple[float, int, str]] = []
    seq = itertools.count()
    now = 0.0
    finished: set[str] = set()

    while len(finished) < n:
        ready.sort(key=lambda tid: (ready_since[tid], tid))
        started_one = False
        for tid in list(ready):
            pool = task_by_id[tid].pool
            if pool_free[pool] > 0:
                ready.remove(tid)
                start[tid] = now
                wait[tid] = now - ready_since[tid]
                pool_free[pool] -= 1
                heapq.heappush(events, (now + durations[tid], next(seq), tid))
                started_one = True
                break
        if started_one:
            continue
        if len(finished) == n:
            break
        if events:
            event_time = events[0][0]
            now = max(now, event_time)
            while events and events[0][0] <= now + EPSILON:
                _, _, tid = heapq.heappop(events)
                pool = task_by_id[tid].pool
                pool_free[pool] += 1
                pool_busy[pool] += durations[tid]
                finish[tid] = now
                finished.add(tid)
                for v in sorted(dependents[tid]):
                    indegree[v] -= 1
                    if indegree[v] == 0:
                        ready.append(v)
                        ready_since[v] = now
        else:
            raise ValueError("Simulation stalled; check dependencies and resource capacity")

    makespan = max(finish.values(), default=0.0)
    return {
        "makespan_min": makespan,
        "wait_min": wait,
        "start_min": start,
        "finish_min": finish,
        "pool_busy_min": pool_busy,
    }


def _summarize(samples: Sequence[float], unit: str = "min") -> Dict[str, Any]:
    if not samples:
        interval = UncertaintyInterval(low=0.0, high=0.0, point=0.0, unit=unit)
        return interval.to_dict()
    low = min(samples)
    high = max(samples)
    point = statistics.fmean(samples)
    if point < low:
        point = low
    if point > high:
        point = high
    interval = UncertaintyInterval(low=low, high=high, point=point, unit=unit)
    return interval.to_dict()


def simulate_discrete_event_queue(
    tasks: Sequence[Mapping[str, Any]],
    *,
    seed: int = DEFAULT_SEED,
    replications: int = DEFAULT_REPLICATIONS,
    resource_pools: Any = None,
    only_incomplete: bool = False,
) -> Dict[str, Any]:
    """Run a seeded discrete-event queue simulation over named resource pools."""
    if isinstance(seed, bool):
        raise ValueError("seed must be an integer")
    try:
        seed_int = int(seed)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"seed must be an integer; got {seed!r}") from exc
    if isinstance(seed, float) and seed != seed_int:
        raise ValueError(f"seed must be an integer; got {seed!r}")
    if isinstance(replications, bool):
        raise ValueError("replications must be an integer >= 1")
    try:
        replications_int = int(replications)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"replications must be an integer >= 1; got {replications!r}") from exc
    if replications_int < 1 or (isinstance(replications, float) and replications != replications_int):
        raise ValueError(f"replications must be an integer >= 1; got {replications!r}")

    normalized_all = _normalize_tasks(tasks)
    if only_incomplete:
        included_ids = {t.id for t in normalized_all if not t.done}
        normalized: List[QueueTask] = []
        for task in normalized_all:
            if task.done:
                continue
            rewritten_deps = tuple(d for d in task.deps if d in included_ids)
            normalized.append(QueueTask(**{**task.__dict__, "deps": rewritten_deps}))
    else:
        normalized = list(normalized_all)

    _topological_order(normalized)
    pool_capacity = _normalize_resource_pools(resource_pools, normalized)
    pool_names = sorted(pool_capacity)
    task_by_id = {t.id: t for t in normalized}
    sorted_ids = sorted(task_by_id)

    replications_data: List[Dict[str, Any]] = []
    for replication in range(replications_int):
        rng = random.Random(seed_int + replication)
        durations = {tid: _sample_duration(task_by_id[tid].duration_min, rng) for tid in sorted_ids}
        result = _run_replication(normalized, durations, pool_capacity)
        result["sampled_duration_min"] = durations
        replications_data.append(result)

    makespans = [float(r["makespan_min"]) for r in replications_data]
    makespan_min = _summarize(makespans)
    mean_wait_samples = [
        statistics.fmean((r["wait_min"] or {}).values()) if r["wait_min"] else 0.0
        for r in replications_data
    ]
    total_wait_samples = [sum((r["wait_min"] or {}).values()) for r in replications_data]
    mean_wait_min_per_task = _summarize(mean_wait_samples)
    total_wait_min = _summarize(total_wait_samples)

    per_task: Dict[str, Any] = {}
    for tid in sorted_ids:
        per_task[tid] = {
            "id": tid,
            "label": task_by_id[tid].label,
            "pool": task_by_id[tid].pool,
            "duration_min": task_by_id[tid].duration_min.to_dict(),
            "sampled_duration_min": _summarize([float(r["sampled_duration_min"][tid]) for r in replications_data]),
            "wait_min": _summarize([float(r["wait_min"].get(tid, 0.0)) for r in replications_data]),
            "start_min": _summarize([float(r["start_min"].get(tid, 0.0)) for r in replications_data]),
            "finish_min": _summarize([float(r["finish_min"].get(tid, 0.0)) for r in replications_data]),
        }

    pools_output: List[Dict[str, Any]] = []
    pool_uncertainty: Dict[str, Any] = {}
    for pool in pool_names:
        capacity = pool_capacity[pool]
        busy_samples = [float(r["pool_busy_min"].get(pool, 0.0)) for r in replications_data]
        utilization_samples = [
            (busy / (float(r["makespan_min"]) * capacity)) if float(r["makespan_min"]) > EPSILON else 0.0
            for busy, r in zip(busy_samples, replications_data)
        ]
        busy_min = _summarize(busy_samples)
        utilization = _summarize(utilization_samples, unit="ratio")
        pool_task_count = sum(1 for t in normalized if t.pool == pool)
        pools_output.append(
            {
                "name": pool,
                "label": POOL_LABELS.get(pool, pool.replace("_", " ")),
                "capacity": capacity,
                "tasks_routed": pool_task_count,
                "busy_min": busy_min,
                "utilization": utilization,
            }
        )
        pool_uncertainty[pool] = {"busy_min": busy_min, "utilization": utilization}

    return {
        "seed": seed_int,
        "replications": replications_int,
        "rng": "random.Random(seed + replication_index); per-replication durations sampled in task-id order",
        "tasks_modeled": len(normalized),
        "makespan_min": makespan_min,
        "mean_wait_min_per_task": mean_wait_min_per_task,
        "total_wait_min": total_wait_min,
        "resource_pools": pools_output,
        "per_task": per_task,
        "uncertainty_intervals": {
            "makespan_min": makespan_min,
            "mean_wait_min_per_task": mean_wait_min_per_task,
            "total_wait_min": total_wait_min,
            "per_pool": pool_uncertainty,
            "per_task": {tid: per_task[tid]["wait_min"] for tid in per_task},
        },
    }


def _fmt(value: float) -> str:
    rounded = round(float(value), 3)
    if rounded == 0:
        rounded = 0.0
    text = f"{rounded:.3f}".rstrip("0").rstrip(".")
    return text if text else "0"


def _interval_phrase(interval: Mapping[str, Any], unit: str = "min") -> str:
    unit_str = f" {unit}" if unit else ""
    return (
        f"{_fmt(interval['point'])}{unit_str} "
        f"(uncertainty interval [{_fmt(interval['low'])}, {_fmt(interval['high'])}]{unit_str})"
    )


def simulation_findings(simulation: Mapping[str, Any], *, item: str = "simulate", owner: str = "ops-manager") -> List[Dict[str, str]]:
    makespan = simulation["makespan_min"]
    pool_names = [p["name"] for p in simulation["resource_pools"]]
    findings: List[Dict[str, str]] = [
        {
            "kind": "seeded_sim_estimate",
            "status": "observed",
            "item": item,
            "detail": (
                f"Seeded discrete-event queue; seed={simulation['seed']}; replications={simulation['replications']}; "
                f"tasks={simulation['tasks_modeled']}; makespan {_interval_phrase(makespan)}; "
                f"mean wait per task {_interval_phrase(simulation['mean_wait_min_per_task'])}; "
                f"resource pools: {', '.join(pool_names)}."
            ),
            "owner": owner,
        }
    ]
    for pool in simulation["resource_pools"]:
        utilization = pool["utilization"]
        busy = pool["busy_min"]
        findings.append(
            {
                "kind": "resource_pool",
                "status": "observed",
                "item": pool["name"],
                "detail": (
                    f"{pool['label']}: capacity={pool['capacity']}; tasks_routed={pool['tasks_routed']}; "
                    f"utilization {_interval_phrase(utilization, unit='')}; busy {_interval_phrase(busy)}."
                ),
                "owner": owner,
            }
        )
    return findings


def critical_path_findings(report: CriticalPathReport, *, item: str = "critical-path", owner: str = "ops-manager") -> List[Dict[str, str]]:
    interval = report.total_duration_interval_min.to_dict()
    chain = " -> ".join(report.critical_path) if report.critical_path else "(no tasks)"
    status = "observed" if report.tasks else "unknown"
    findings: List[Dict[str, str]] = [
        {
            "kind": "critical_path",
            "status": status,
            "item": item,
            "detail": (
                f"Critical path: {chain}; total {_interval_phrase(interval)}; "
                f"scenario totals low/point/high: {_fmt(report.scenario_total_duration_min.get('low', 0.0))}/"
                f"{_fmt(report.scenario_total_duration_min.get('point', 0.0))}/"
                f"{_fmt(report.scenario_total_duration_min.get('high', 0.0))} min."
            ),
            "owner": owner,
        }
    ]
    for task in report.tasks:
        duration = task.duration_min.to_dict()
        marker = "CRITICAL" if task.critical else "non-critical"
        findings.append(
            {
                "kind": "critical_path_task",
                "status": "observed",
                "item": task.id,
                "detail": (
                    f"{task.label}; duration {_interval_phrase(duration)}; "
                    f"ES={_fmt(task.earliest_start_min)}; EF={_fmt(task.earliest_finish_min)}; "
                    f"LS={_fmt(task.latest_start_min)}; LF={_fmt(task.latest_finish_min)}; "
                    f"slack={_fmt(task.slack_min)} min; {marker}."
                ),
                "owner": owner if task.critical else "none",
            }
        )
    return findings

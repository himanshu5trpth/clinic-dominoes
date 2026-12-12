"""Tests for seeded discrete-event simulation and critical-path reporting."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "skills" / "domino" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from domain_engine import run_workflow
from simulation import (
    IMAGING_UPLOADERS,
    INTAKE_COORDINATORS,
    INTERPRETERS,
    UncertaintyInterval,
    compute_critical_path,
    duration_interval_from_task,
    simulate_discrete_event_queue,
)


def _task(tid: str, duration: object, deps: list[str] | None = None, **extra: object) -> dict:
    task = {"id": tid, "label": tid, "done": False, "duration_min": duration, "deps": deps or []}
    task.update(extra)
    return task


class TestUncertaintyInterval(unittest.TestCase):
    def test_numeric_exact_interval(self) -> None:
        interval = duration_interval_from_task(_task("A", 5))
        self.assertEqual(interval.low, 5.0)
        self.assertEqual(interval.point_estimate, 5.0)
        self.assertEqual(interval.high, 5.0)
        self.assertEqual(interval.to_dict()["point"], 5.0)

    def test_list_and_mapping_intervals(self) -> None:
        listed = duration_interval_from_task(_task("A", [3, 8]))
        self.assertEqual((listed.low, listed.point_estimate, listed.high), (3.0, 5.5, 8.0))
        mapped = duration_interval_from_task(_task("A", {"low": 3, "point": 4, "high": 8}))
        self.assertEqual((mapped.low, mapped.point_estimate, mapped.high), (3.0, 4.0, 8.0))
        triple = duration_interval_from_task(_task("A", [3, 4, 8]))
        self.assertEqual((triple.low, triple.point_estimate, triple.high), (3.0, 4.0, 8.0))

    def test_invalid_intervals_rejected(self) -> None:
        with self.assertRaises(ValueError):
            UncertaintyInterval(low=5, high=1)
        with self.assertRaises(ValueError):
            UncertaintyInterval(low=1, high=5, point=6)
        with self.assertRaises(ValueError):
            UncertaintyInterval(low=-1, high=5)
        with self.assertRaises(ValueError):
            duration_interval_from_task(_task("A", {"low": 1, "high": "nope"}))


class TestDiscreteEventSimulator(unittest.TestCase):
    def test_single_pool_queue_serializes_work_and_reports_wait(self) -> None:
        tasks = [_task("A", 5, pool=INTAKE_COORDINATORS), _task("B", 5, pool=INTAKE_COORDINATORS)]
        result = simulate_discrete_event_queue(tasks, seed=7, replications=1)
        makespan = result["makespan_min"]
        self.assertEqual(makespan["low"], 10.0)
        self.assertEqual(makespan["point"], 10.0)
        self.assertEqual(makespan["high"], 10.0)
        self.assertEqual(result["per_task"]["B"]["wait_min"]["point"], 5.0)
        self.assertEqual(result["per_task"]["B"]["start_min"]["point"], 5.0)
        pools = {p["name"]: p for p in result["resource_pools"]}
        self.assertEqual(pools[INTAKE_COORDINATORS]["utilization"]["point"], 1.0)

    def test_resource_pools_and_capacity(self) -> None:
        tasks = [_task("A", 5, pool="intake coordinators"), _task("B", 5, pool=INTAKE_COORDINATORS)]
        pools_one = {INTAKE_COORDINATORS: 1, INTERPRETERS: 1, IMAGING_UPLOADERS: 1}
        pools_two = {INTAKE_COORDINATORS: 2, INTERPRETERS: 1, IMAGING_UPLOADERS: 1}
        one = simulate_discrete_event_queue(tasks, seed=1, replications=1, resource_pools=pools_one)
        two = simulate_discrete_event_queue(tasks, seed=1, replications=1, resource_pools=pools_two)
        self.assertEqual(one["makespan_min"]["point"], 10.0)
        self.assertEqual(two["makespan_min"]["point"], 5.0)
        names = {p["name"] for p in two["resource_pools"]}
        self.assertTrue({INTAKE_COORDINATORS, INTERPRETERS, IMAGING_UPLOADERS}.issubset(names))

    def test_distinct_pools_run_concurrently(self) -> None:
        tasks = [
            _task("INTAKE", 5, pool=INTAKE_COORDINATORS),
            _task("INTERPRET", 5, pool=INTERPRETERS),
            _task("UPLOAD", 5, pool=IMAGING_UPLOADERS),
        ]
        result = simulate_discrete_event_queue(tasks, seed=3, replications=1)
        self.assertEqual(result["makespan_min"]["point"], 5.0)
        routed = {p["name"]: p["tasks_routed"] for p in result["resource_pools"]}
        self.assertEqual(routed[INTAKE_COORDINATORS], 1)
        self.assertEqual(routed[INTERPRETERS], 1)
        self.assertEqual(routed[IMAGING_UPLOADERS], 1)

    def test_dependencies_order_and_done_tasks_filter(self) -> None:
        tasks = [
            _task("A", 5, done=True),
            _task("B", 5, deps=["A"], pool=INTERPRETERS),
            _task("C", 5, deps=["B"], pool=IMAGING_UPLOADERS),
        ]
        result = simulate_discrete_event_queue(tasks, seed=5, replications=1, only_incomplete=True)
        self.assertEqual(result["tasks_modeled"], 2)
        per_task = result["per_task"]
        self.assertNotIn("A", per_task)
        self.assertEqual(per_task["B"]["start_min"]["point"], 0.0)
        self.assertEqual(per_task["C"]["start_min"]["point"], 5.0)
        self.assertEqual(result["makespan_min"]["point"], 10.0)

    def test_fixed_seed_reproducibility_and_uncertainty_intervals(self) -> None:
        tasks = [
            _task("A", [1, 9], pool=INTAKE_COORDINATORS),
            _task("B", {"low": 2, "point": 3, "high": 4}, pool=INTERPRETERS),
            _task("C", [5, 5], deps=["A"], pool=IMAGING_UPLOADERS),
        ]
        first = simulate_discrete_event_queue(tasks, seed=2026, replications=50, resource_pools={INTAKE_COORDINATORS: 2})
        second = simulate_discrete_event_queue(tasks, seed=2026, replications=50, resource_pools={INTAKE_COORDINATORS: 2})
        self.assertEqual(first, second)
        other_seed = simulate_discrete_event_queue(tasks, seed=2027, replications=50, resource_pools={INTAKE_COORDINATORS: 2})
        self.assertNotEqual(first["makespan_min"], other_seed["makespan_min"])
        for interval in (first["makespan_min"], first["mean_wait_min_per_task"], first["total_wait_min"]):
            self.assertLessEqual(interval["low"], interval["point"])
            self.assertLessEqual(interval["point"], interval["high"])
        for task in first["per_task"].values():
            self.assertIn("duration_min", task)
            self.assertIn("wait_min", task)
            for interval in (task["duration_min"], task["wait_min"], task["start_min"], task["finish_min"]):
                self.assertLessEqual(interval["low"], interval["point"])
                self.assertLessEqual(interval["point"], interval["high"])

    def test_invalid_resource_pool_and_replications(self) -> None:
        with self.assertRaises(ValueError):
            simulate_discrete_event_queue([_task("A", 1, pool="not_declared")], replications=1)
        with self.assertRaises(ValueError):
            simulate_discrete_event_queue([_task("A", 1)], replications=0)
        with self.assertRaises(ValueError):
            simulate_discrete_event_queue([_task("A", 1)], resource_pools={INTAKE_COORDINATORS: 0})

    def test_empty_task_set(self) -> None:
        result = simulate_discrete_event_queue([], seed=42, replications=3)
        self.assertEqual(result["tasks_modeled"], 0)
        self.assertEqual(result["makespan_min"]["point"], 0.0)
        self.assertEqual(result["per_task"], {})
        names = {p["name"] for p in result["resource_pools"]}
        self.assertTrue({INTAKE_COORDINATORS, INTERPRETERS, IMAGING_UPLOADERS}.issubset(names))


class TestCriticalPath(unittest.TestCase):
    def test_classic_cpm_schedule_and_critical_chain(self) -> None:
        tasks = [
            _task("A", 3),
            _task("B", 2, deps=["A"]),
            _task("C", 4, deps=["A"]),
            _task("D", 2, deps=["B", "C"]),
        ]
        report = compute_critical_path(tasks)
        self.assertEqual(report.total_duration_min, 9.0)
        self.assertEqual(report.critical_path, ["A", "C", "D"])
        schedule = {t.id: t for t in report.tasks}
        self.assertEqual(schedule["A"].earliest_start_min, 0.0)
        self.assertEqual(schedule["A"].earliest_finish_min, 3.0)
        self.assertEqual(schedule["B"].slack_min, 2.0)
        self.assertFalse(schedule["B"].critical)
        self.assertEqual(schedule["B"].latest_start_min, 5.0)
        self.assertEqual(schedule["C"].slack_min, 0.0)
        self.assertTrue(schedule["C"].critical)
        self.assertEqual(schedule["D"].earliest_start_min, 7.0)
        self.assertEqual(schedule["D"].latest_finish_min, 9.0)

    def test_explicit_uncertainty_intervals_drive_scenario_totals(self) -> None:
        tasks = [_task("A", [3, 4, 5]), _task("B", [4, 4], deps=["A"])]
        report = compute_critical_path(tasks)
        data = report.to_dict()
        interval = data["total_duration_interval_min"]
        self.assertEqual(interval["low"], 7.0)
        self.assertEqual(interval["point"], 8.0)
        self.assertEqual(interval["high"], 9.0)
        self.assertEqual(data["scenario_total_duration_min"], {"low": 7.0, "point": 8.0, "high": 9.0})
        self.assertEqual(report.critical_path, ["A", "B"])
        per_task = {t["id"]: t for t in data["tasks"]}
        self.assertEqual(per_task["A"]["duration_min"]["low"], 3.0)
        self.assertEqual(per_task["A"]["duration_min"]["high"], 5.0)
        self.assertIn("uncertainty_intervals", data)

    def test_order_independence_and_cycle_rejection(self) -> None:
        tasks = [_task("D", 2, deps=["B", "C"]), _task("B", 2, deps=["A"]), _task("A", 3), _task("C", 4, deps=["A"])]
        report = compute_critical_path(tasks)
        self.assertEqual(report.total_duration_min, 9.0)
        with self.assertRaises(ValueError):
            compute_critical_path([_task("A", 1, deps=["B"]), _task("B", 1, deps=["A"])])

    def test_empty_dag(self) -> None:
        report = compute_critical_path([])
        self.assertEqual(report.total_duration_min, 0.0)
        self.assertEqual(report.critical_path, [])
        self.assertEqual(report.tasks, [])
        self.assertEqual(report.total_duration_interval_min.point_estimate, 0.0)


class TestRunWorkflowIntegration(unittest.TestCase):
    def _payload(self) -> dict:
        return {
            "tenant_id": "clinic-spec-01",
            "subject_id": "synthetic-day-1",
            "policy_version": "ops-dag-v1",
            "feed_current": True,
            "scope_complete": True,
            "seed": 123,
            "tasks": [
                _task("A", [3, 5], pool=INTAKE_COORDINATORS),
                _task("B", 4, deps=["A"], pool=INTERPRETERS),
                _task("C", {"low": 2, "high": 6}, deps=["A"], pool=IMAGING_UPLOADERS),
            ],
        }

    def test_critical_path_subcommand(self) -> None:
        payload = self._payload()
        for task in payload["tasks"]:
            task["done"] = True
        result = run_workflow(payload, subcommand="critical-path", dry_run=True)
        self.assertEqual(result["shape_errors"], [])
        self.assertIn("critical_path", result)
        cp = result["critical_path"]
        self.assertEqual(cp["critical_path"], ["A", "B"])
        self.assertEqual(cp["total_duration_min"], 8.0)
        self.assertEqual(cp["total_duration_interval_min"]["low"], 7.0)
        self.assertEqual(cp["total_duration_interval_min"]["high"], 11.0)
        kinds = {f["kind"] for f in result["findings"]}
        self.assertIn("critical_path", kinds)
        self.assertIn("critical_path_task", kinds)
        self.assertEqual(result["decision"], "draft")

    def test_simulate_subcommand_is_seeded_with_resource_pools_and_intervals(self) -> None:
        payload = self._payload()
        config = {"replications": 25, "resource_pools": {INTAKE_COORDINATORS: 2, INTERPRETERS: 1, IMAGING_UPLOADERS: 3}}
        first = run_workflow(payload, subcommand="simulate", dry_run=True, config=config)
        second = run_workflow(payload, subcommand="simulate", dry_run=True, config=config)
        self.assertEqual(first["simulation"], second["simulation"])
        self.assertEqual(first["findings"], second["findings"])
        self.assertEqual(first["shape_errors"], [])
        sim = first["simulation"]
        self.assertEqual(sim["seed"], 123)
        self.assertEqual(sim["replications"], 25)
        pools = {p["name"]: p for p in sim["resource_pools"]}
        self.assertEqual(pools[INTAKE_COORDINATORS]["capacity"], 2)
        self.assertEqual(pools[INTERPRETERS]["capacity"], 1)
        self.assertEqual(pools[IMAGING_UPLOADERS]["capacity"], 3)
        self.assertTrue(any(f["kind"] == "seeded_sim_estimate" for f in first["findings"]))

    def test_draft_gate_and_tenant_isolation_still_enforced(self) -> None:
        payload = self._payload()
        payload["feed_current"] = False
        result = run_workflow(payload, subcommand="critical-path", dry_run=True)
        self.assertEqual(result["decision"], "review")
        payload["tenant_id"] = ""
        with self.assertRaises(Exception):
            run_workflow(payload, subcommand="simulate")

    def test_cli_critical_path_and_simulate(self) -> None:
        cli = SCRIPTS_DIR / "domino.py"
        fixture = REPO_ROOT / "fixtures" / "specialty_day.json"
        for subcommand in ("critical-path", "simulate"):
            proc = subprocess.run(
                [sys.executable, str(cli), subcommand, "--fixture", str(fixture), "--format", "json", "--dry-run"],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            output = json.loads(proc.stdout)
            self.assertEqual(output["subcommand"], subcommand)
            self.assertEqual(output["shape_errors"], [])
            if subcommand == "critical-path":
                self.assertIn("critical_path", output)
            else:
                self.assertIn("simulation", output)


if __name__ == "__main__":
    unittest.main()

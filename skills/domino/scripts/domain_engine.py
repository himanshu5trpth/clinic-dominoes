"""Domain engine for Clinic Dominoes (domino)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from evidence_store import EvidenceStore, SourceRecord, TenantIsolationError
from neurosymbolic import (
    GateDecision,
    GateInput,
    KGNode,
    KnowledgeHyperGraph,
    QualifiedRelation,
    WorkflowDAG,
    check_required_event,
    draft_gate,
    sanitize_untrusted_text,
)
from ontology_io import export_jsonld, validate_graph_shapes

SKILL_NAME = 'Clinic Dominoes'
SKILL_SLUG = 'clinic-dominoes'
ALIAS = 'domino'
VERSION = "0.1.0"
QUIP = 'Spotting the missing outside MRI disc three days before the clinic morning turns into Tetris.'


def run_workflow(
    data: Dict[str, Any],
    subcommand: str = 'load',
    dry_run: bool = False,
    config: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    tenant_id = str(data.get("tenant_id") or (config or {}).get("tenant_id") or "")
    subject_id = str(data.get("subject_id") or "")
    policy_version = data.get("policy_version")
    feed_current = bool(data.get("feed_current", False))
    scope_complete = bool(data.get("scope_complete", False))

    if not tenant_id:
        raise TenantIsolationError("Missing tenant_id; cross-tenant guard blocked execution.")

    store = EvidenceStore(tenant_id=tenant_id)
    graph = KnowledgeHyperGraph(tenant_id=tenant_id)
    dag = WorkflowDAG()

    tasks = data.get("tasks", [])
    tmap = {t["id"]: t for t in tasks}
    findings = []
    blocked_any = False
    for t in tasks:
        tid = t["id"]
        dag.add_node(tid)
        graph.add_node(KGNode(tid, "AdministrativePrerequisite", t["label"], {"done": t["done"], "duration_min": t["duration_min"]}))
        for dep in t.get("deps", []):
            dag.add_dependency(dep, tid)
    topo = dag.topological_order()
    for tid in topo:
        t = tmap[tid]
        incomplete_deps = [d for d in t.get("deps", []) if not tmap[d]["done"]]
        if not t["done"] or incomplete_deps:
            blocked_any = True
            findings.append({"kind": "critical_blocker" if not t["done"] else "blocked_downstream", "status": "unknown" if not scope_complete else "not_observed", "item": tid, "detail": f"{t['label']} (est {t['duration_min']}m); upstream incomplete: {', '.join(incomplete_deps) or 'self'}.", "owner": "clinic-coordinator"})
        else:
            findings.append({"kind": "prereq_satisfied", "status": "observed", "item": tid, "detail": f"{t['label']} confirmed.", "owner": "none"})

    if subcommand == "simulate":
        seed = int(data.get("seed", 42))
        total_remaining = sum(t["duration_min"] for t in tasks if not t["done"])
        findings.append({"kind": "seeded_sim_estimate", "status": "observed", "item": f"seed-{seed}", "detail": f"Hypothetical remaining admin time (seed={seed}): {total_remaining} min (1-staff) vs {max(10, total_remaining // 2)} min (2-staff).", "owner": "ops-manager"})

    graph.add_hyperedge(QualifiedRelation(f"ops-{subject_id}", "WorkflowSchedule", {"schedule": subject_id, "policy": str(policy_version or "v1")}, tuple(topo or [subject_id]), "clinic-ops", str(policy_version or "v1"), "not_observed" if blocked_any else "observed"))

    decision = draft_gate(GateInput(
        tenant_matches=True,
        subject_verified=bool(subject_id),
        authorized=True,
        source_current=feed_current,
        evidence_complete=scope_complete and not blocked_any,
        conflict_present=False,
        policy_version_known=bool(policy_version),
    ))

    repo_root = Path(__file__).resolve().parents[3]
    ctx_path = repo_root / "ontology" / "context.jsonld"
    if not ctx_path.exists():
        ctx_path = Path(__file__).resolve().parents[1] / "assets" / "context.jsonld"
    jsonld = export_jsonld(graph, ctx_path)
    shape_errors = validate_graph_shapes(jsonld)
    if shape_errors:
        decision = GateDecision.REVIEW

    return {
        "skill": SKILL_NAME,
        "slug": SKILL_SLUG,
        "alias": ALIAS,
        "version": VERSION,
        "subcommand": subcommand,
        "dry_run": dry_run,
        "tenant_id": tenant_id,
        "subject_id": subject_id,
        "decision": decision.value,
        "feed_current": feed_current,
        "scope_complete": scope_complete,
        "findings": findings,
        "shape_errors": shape_errors,
        "record_count": len(store.all_records()),
        "node_count": len(graph.nodes),
        "hyperedge_count": len(graph.hyperedges),
        "jsonld": jsonld,
    }

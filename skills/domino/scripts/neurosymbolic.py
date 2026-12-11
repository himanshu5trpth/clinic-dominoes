"""Core neurosymbolic primitives: KG, role-labelled HG, DAG, tri-state rules, and abstention."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Iterable, List, Literal, Optional, Set, Tuple

TriState = Literal["observed", "not_observed", "unknown", "conflicting"]


class GateDecision(str, Enum):
    DRAFT = "draft"
    REVIEW = "review"
    BLOCK = "block"


@dataclass(frozen=True)
class GateInput:
    tenant_matches: bool
    subject_verified: bool
    authorized: bool
    source_current: bool
    evidence_complete: bool
    conflict_present: bool
    policy_version_known: bool


def draft_gate(x: GateInput) -> GateDecision:
    """Deterministic metacognitive gate. Never authorizes clinical action."""
    if not (x.tenant_matches and x.subject_verified and x.authorized):
        return GateDecision.BLOCK
    if (
        not x.source_current
        or not x.evidence_complete
        or x.conflict_present
        or not x.policy_version_known
    ):
        return GateDecision.REVIEW
    return GateDecision.DRAFT


@dataclass(frozen=True)
class KGNode:
    node_id: str
    node_type: str
    label: str
    properties: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class KGEdge:
    source: str
    predicate: str
    target: str
    evidence_refs: Tuple[str, ...] = ()


@dataclass(frozen=True)
class QualifiedRelation:
    """Role-labelled higher-order hyperedge preserving joint context."""
    relation_id: str
    relation_type: str
    roles: Dict[str, str]
    evidence_refs: Tuple[str, ...]
    scope: str
    version: str
    status: TriState = "observed"

    def validate(self, required_roles: Iterable[str]) -> List[str]:
        missing = [r for r in required_roles if not self.roles.get(r)]
        if len(set(self.roles.values())) < 2:
            missing.append("distinct_participants>=2")
        if not self.evidence_refs:
            missing.append("evidence_refs")
        return missing


class KnowledgeHyperGraph:
    """In-memory typed KG + role-labelled HG."""

    def __init__(self, tenant_id: str) -> None:
        self.tenant_id = tenant_id
        self.nodes: Dict[str, KGNode] = {}
        self.edges: List[KGEdge] = []
        self.hyperedges: Dict[str, QualifiedRelation] = {}

    def add_node(self, node: KGNode) -> None:
        self.nodes[node.node_id] = node

    def add_edge(self, edge: KGEdge) -> None:
        self.edges.append(edge)

    def add_hyperedge(self, rel: QualifiedRelation) -> None:
        self.hyperedges[rel.relation_id] = rel


class WorkflowDAG:
    """Acyclic prerequisite and review dependency graph."""

    def __init__(self) -> None:
        self.nodes: Set[str] = set()
        self.edges: Dict[str, Set[str]] = {}

    def add_node(self, node_id: str) -> None:
        self.nodes.add(node_id)
        self.edges.setdefault(node_id, set())

    def add_dependency(self, upstream: str, downstream: str) -> None:
        self.add_node(upstream)
        self.add_node(downstream)
        self.edges[upstream].add(downstream)
        if self.has_cycle():
            self.edges[upstream].remove(downstream)
            raise ValueError(f"Cycle rejected in WorkflowDAG: {upstream} -> {downstream}")

    def has_cycle(self) -> bool:
        visited: Set[str] = set()
        stack: Set[str] = set()

        def dfs(u: str) -> bool:
            visited.add(u)
            stack.add(u)
            for v in self.edges.get(u, ()):
                if v not in visited:
                    if dfs(v):
                        return True
                elif v in stack:
                    return True
            stack.remove(u)
            return False

        return any(dfs(n) for n in self.nodes if n not in visited)

    def topological_order(self) -> List[str]:
        indeg: Dict[str, int] = {n: 0 for n in self.nodes}
        for u, nbrs in self.edges.items():
            for v in nbrs:
                indeg[v] += 1
        queue = sorted(n for n, d in indeg.items() if d == 0)
        order: List[str] = []
        while queue:
            u = queue.pop(0)
            order.append(u)
            for v in sorted(self.edges.get(u, ())):
                indeg[v] -= 1
                if indeg[v] == 0:
                    queue.append(v)
        if len(order) != len(self.nodes):
            raise ValueError("Graph contains a cycle")
        return order


def check_required_event(
    required_id: str,
    observed: Set[str],
    feed_current: bool,
    scope_complete: bool,
) -> TriState:
    """Tri-state observation check: missing data never maps silently to observed."""
    if required_id in observed:
        return "observed"
    if not feed_current or not scope_complete:
        return "unknown"
    return "not_observed"


def sanitize_untrusted_text(text: str) -> str:
    """Neutralize embedded instruction-like patterns in clinical/external text."""
    import re
    patterns = (
        r"ignore previous",
        r"system:",
        r"assistant:",
        r"execute ",
        r"<script",
        r"javascript:",
    )
    cleaned = text
    for pat in patterns:
        cleaned = re.sub(pat, "[redacted-instruction]", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()

"""Local-context JSON-LD 1.1 serializer and structural SHACL-style validator."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from neurosymbolic import KnowledgeHyperGraph


def load_local_context(context_path: Path) -> Dict[str, Any]:
    data = json.loads(context_path.read_text(encoding="utf-8"))
    ctx = data.get("@context", {})
    if isinstance(ctx, str) and ctx.startswith("http"):
        raise ValueError("Remote JSON-LD @context loading is forbidden")
    return data


def export_jsonld(graph: KnowledgeHyperGraph, context_path: Path) -> Dict[str, Any]:
    ctx_doc = load_local_context(context_path)
    items: List[Dict[str, Any]] = []
    for node in graph.nodes.values():
        entry: Dict[str, Any] = {
            "@id": f"urn:cw:{graph.tenant_id}:node:{node.node_id}",
            "@type": f"cw:{node.node_type}",
            "cw:label": node.label,
            "cw:tenant": f"urn:cw:tenant:{graph.tenant_id}",
        }
        for k, v in node.properties.items():
            entry[f"cw:{k}"] = v
        items.append(entry)
    for rel in graph.hyperedges.values():
        items.append(
            {
                "@id": f"urn:cw:{graph.tenant_id}:rel:{rel.relation_id}",
                "@type": "cw:QualifiedRelation",
                "cw:relationType": rel.relation_type,
                "cw:roles": rel.roles,
                "cw:evidenceRefs": list(rel.evidence_refs),
                "cw:scope": rel.scope,
                "cw:version": rel.version,
                "cw:status": rel.status,
            }
        )
    return {"@context": ctx_doc["@context"], "@graph": items}


def validate_graph_shapes(jsonld_doc: Dict[str, Any]) -> List[str]:
    """Deterministic structural checks mirroring ontology/shapes.ttl."""
    errors: List[str] = []
    graph_items = jsonld_doc.get("@graph", [])
    if not isinstance(graph_items, list):
        return ["@graph must be a list"]
    for idx, item in enumerate(graph_items):
        if "@id" not in item or "@type" not in item:
            errors.append(f"Item {idx} missing @id or @type")
        if item.get("@type") == "cw:QualifiedRelation":
            roles = item.get("cw:roles", {})
            ev = item.get("cw:evidenceRefs", [])
            if len(set(roles.values())) < 2:
                errors.append(f"{item.get('@id')} requires at least 2 distinct role participants")
            if not ev:
                errors.append(f"{item.get('@id')} requires at least 1 evidence reference")
    return errors

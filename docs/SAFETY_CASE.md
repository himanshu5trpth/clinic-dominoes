# Safety Case — Clinic Dominoes

| Hazard | Cause | Deterministic Control |
|---|---|---|
| Cross-tenant leak | Wrong tenant context | `EvidenceStore` rejects mismatched `tenant_id` |
| Silent guess on missing feed | Incomplete exchange | Tri-state returns `unknown`, `draft_gate` routes to `review` |
| Prompt injection in text | Hostile document narrative | `sanitize_untrusted_text()` + no dynamic tool dispatch |

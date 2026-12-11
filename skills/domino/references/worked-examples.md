# Worked Examples — Clinic Dominoes (`/domino`)

## Example 1: Primary synthetic workflow (`missing_prereq.json`)

```bash
python skills/domino/scripts/domino.py load --fixture fixtures/missing_prereq.json --verbose
```

- Verifies tenant isolation and SHA-256 source record provenance.
- Builds typed KG nodes and role-labelled `QualifiedRelation` hyperedges.
- Returns explicit gate status (`draft` or `review`) with owner accountability.

## Example 2: JSON-LD dry-run export

```bash
python skills/domino/scripts/domino.py report --fixture fixtures/specialty_day.json --format jsonld --dry-run
```

- Emits local-context JSON-LD 1.1 (`@context` + `@graph`) validated against `ontology/shapes.ttl`.

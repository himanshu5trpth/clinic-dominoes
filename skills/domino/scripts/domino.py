"""CLI entrypoint for Clinic Dominoes (`domino` / `/domino`)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from domain_engine import ALIAS, QUIP, SKILL_NAME, VERSION, run_workflow

SUBCOMMANDS = ['load', 'critical-path', 'simulate', 'plan-b', 'report']


def _format_table(result: Dict[str, Any], verbose: bool) -> str:
    lines = [
        f"=== {SKILL_NAME} ({ALIAS} v{VERSION}) ===",
        f"{QUIP}",
        f"Subcommand : {result['subcommand']} | Dry-run: {result['dry_run']}",
        f"Tenant     : {result['tenant_id']} | Subject: {result['subject_id']}",
        f"Gate       : {result['decision'].upper()} (read-only / internal draft only)",
        f"Graph      : {result['node_count']} nodes, {result['hyperedge_count']} qualified relations",
        "-" * 72,
    ]
    for f in result["findings"]:
        lines.append(f"[{f['status'].upper():12s}] {f['item']} ({f['kind']}) -> {f['detail']} [owner: {f['owner']}]")
    if verbose:
        lines.append("-" * 72)
        lines.append(f"feed_current={result['feed_current']} scope_complete={result['scope_complete']} shape_errors={result['shape_errors']}")
    return "\n".join(lines)


def _format_markdown(result: Dict[str, Any]) -> str:
    rows = [
        f"# {SKILL_NAME} (`{result['subcommand']}`)",
        f"- **Gate Decision:** `{result['decision']}`",
        f"- **Tenant / Subject:** `{result['tenant_id']}` / `{result['subject_id']}`",
        "",
        "| Item | Kind | Status | Owner | Detail |",
        "|---|---|---|---|---|",
    ]
    for f in result["findings"]:
        rows.append(f"| {f['item']} | {f['kind']} | {f['status']} | {f['owner']} | {f['detail']} |")
    return "\n".join(rows)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=ALIAS,
        description=f"{SKILL_NAME} — One missing prerequisite. A whole morning behind schedule. (Synthetic/read-only neurosymbolic review tool.)",
    )
    parser.add_argument("subcommand", nargs="?", default=SUBCOMMANDS[0], choices=SUBCOMMANDS, help=f"Workflow command (load, critical-path, simulate, plan-b, report)")
    parser.add_argument("--fixture", type=Path, help="Path to synthetic JSON fixture file")
    parser.add_argument("--config", type=Path, help="Optional JSON policy/tenant config file")
    parser.add_argument("--output", type=Path, help="Write rendered output to file instead of stdout")
    parser.add_argument("--format", choices=["table", "json", "jsonld", "markdown"], default="table", help="Output format")
    parser.add_argument("--verbose", action="store_true", help="Include graph and gate diagnostic metadata")
    parser.add_argument("--dry-run", action="store_true", help="Simulate evaluation without persisting external artifacts")
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parents[3]
    fixture_path = args.fixture
    if fixture_path is None:
        fixtures_dir = repo_root / "fixtures"
        first_fx = sorted(fixtures_dir.glob("*.json"))[0]
        fixture_path = first_fx
    elif not fixture_path.is_absolute() and not fixture_path.exists():
        candidate = repo_root / fixture_path
        if candidate.exists():
            fixture_path = candidate

    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    cfg: Dict[str, Any] = {}
    if args.config:
        cfg = json.loads(args.config.read_text(encoding="utf-8"))

    result = run_workflow(data, subcommand=args.subcommand, dry_run=args.dry_run, config=cfg)

    if args.format == "json":
        out = json.dumps({k: v for k, v in result.items() if k != "jsonld"}, indent=2)
    elif args.format == "jsonld":
        out = json.dumps(result["jsonld"], indent=2)
    elif args.format == "markdown":
        out = _format_markdown(result)
    else:
        out = _format_table(result, verbose=args.verbose)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(out + "\n", encoding="utf-8")
    else:
        print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

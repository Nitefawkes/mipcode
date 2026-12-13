"""Read both daily Python scan layouts without inferring missing identities."""
from __future__ import annotations

from collections import Counter
import re


def daily_runs(record):
    runs = {}
    counts = Counter()
    batches = record.get("python_batches") or []
    groups = [record.get("python_runs") or []] + [b["targets"] for b in batches]
    preflight = record.get("preflight") or {}
    revision = (preflight.get("runtime_mipcode_commit") or preflight.get("mipcode_commit")
                or record.get("mipcode_commit"))
    for group in groups:
        for row in group:
            status = row.get("status")
            counts[status or "unknown"] += 1
            if status != "completed":
                continue
            if row.get("profile", "python") not in {"python", "auto"} or row.get("directory"):
                counts["unsupported_scope"] += 1
                continue
            meta = {field: row.get(field) for field in ("repository", "run_id", "commit")}
            meta["mipcode_commit"] = row.get("mipcode_commit") or revision
            if (not all(isinstance(v, str) and v for v in meta.values())
                    or not re.fullmatch("scan_[a-f0-9]{32}", meta["run_id"])
                    or not re.fullmatch("[a-f0-9]{40}", meta["commit"])
                    or not re.fullmatch("[a-f0-9]{40}", meta["mipcode_commit"])
                    or not re.fullmatch(r"[\w.-]+/[\w.-]+", meta["repository"])):
                counts["missing_identity"] += 1
                continue
            meta["repository"] = meta["repository"].lower()
            if meta["run_id"] in runs:
                if runs[meta["run_id"]] != meta:
                    raise ValueError("conflicting daily run identity")
                counts["duplicate"] += 1
            runs[meta["run_id"]] = meta
    return list(runs.values()), dict(counts)


def main(argv=None):
    """Replay run records into a new sidecar directory, never the source ledger."""
    import argparse
    import json
    from pathlib import Path
    import shutil

    from .precision_shadow import observe, weekly, write_observation
    from .shadow_sources import cached_sources

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("records", nargs="+", type=Path)
    parser.add_argument("--checkouts", type=Path, required=True,
                        help="JSON object mapping lowercase owner/project to a local Git cache")
    parser.add_argument("--output", type=Path, required=True, help="New directory")
    parser.add_argument("--ledger", type=Path, help="Optional existing ledger to copy for feedback")
    parser.add_argument("--snapshot-only", action="store_true")
    args = parser.parse_args(argv)
    registry = json.loads(args.checkouts.read_bytes())
    runs = {}
    counts = Counter()
    for record in args.records:
        rows, status = daily_runs(json.loads(record.read_bytes()))
        counts.update(status)
        for row in rows:
            if runs.setdefault(row["run_id"], row) != row:
                raise ValueError("conflicting daily run identity")
    args.output.mkdir(parents=True, exist_ok=False)
    ledger = args.output / "fp-ledger.jsonl"
    if args.ledger:
        shutil.copyfile(args.ledger, ledger)
    else:
        ledger.touch()
    for row in runs.values():
        path = registry.get(row["repository"])
        data = cached_sources(path, row["commit"], snapshot_only=args.snapshot_only) if path else {}
        receipt = observe({**row, **data, "snapshot_rules": ["api_contract"]})
        write_observation(ledger, receipt)
        counts["mode_" + receipt["source_mode"]] += 1
    report = {"input": dict(counts), "runs": len(runs), **weekly(ledger)}
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Read completed Python scans. Use --prepare-cache DIR for an explicit public GitHub
preflight before offline recording. Pass DIR to the daily --shadow-dir callback or
reuse it with --cache-dir. Without --prepare-cache this runner never goes online.
"""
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
    import http.client
    import json
    from pathlib import Path
    import shutil
    import subprocess

    from .precision_shadow import observe, weekly, write_observation
    from .shadow_sources import cache_path, cached_sources, prepare_cache

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("records", nargs="+", type=Path)
    parser.add_argument("--checkouts", type=Path,
                        help="JSON object mapping lowercase owner/project to a local Git cache")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--cache-dir", type=Path, help="Use previously prepared pairs offline")
    mode.add_argument("--prepare-cache", type=Path, help="Fetch bounded public Python sources before analysis")
    parser.add_argument("--max-fetches", type=int, default=12, choices=range(1, 107), metavar="1..106",
                        help="Upper bound on new revisions for this batch (default 12)")
    parser.add_argument("--output", type=Path, help="New replay directory. Omit for preparation alone.")
    parser.add_argument("--ledger", type=Path, help="Optional existing ledger to copy for feedback")
    parser.add_argument("--snapshot-only", action="store_true")
    args = parser.parse_args(argv)
    cache = args.prepare_cache or args.cache_dir
    if not cache and not args.checkouts:
        parser.error("specify --checkouts, --cache-dir or --prepare-cache")
    if not args.output and (not args.prepare_cache or args.ledger or args.snapshot_only):
        parser.error("specify --output for analysis or use --prepare-cache alone")
    if args.output and args.output.exists():
        raise FileExistsError(args.output)
    registry = json.loads(args.checkouts.read_bytes()) if args.checkouts else {}
    runs = {}
    counts = Counter()
    for record in args.records:
        rows, status = daily_runs(json.loads(record.read_bytes()))
        counts.update(status)
        for row in rows:
            if runs.setdefault(row["run_id"], row) != row:
                raise ValueError("conflicting daily run identity")
    # Finish all acquisition before any observation. No fallback network access in analysis.
    pending = set()
    if args.prepare_cache:
        for row in runs.values():
            repo, head = row["repository"], row["commit"]
            path = cache_path(cache, repo, head)
            if path.is_dir():
                # A directory is not evidence of a usable revision.
                data = cached_sources(path, head)
                if "after" in data or "files" in data:
                    counts["cached"] += 1
                else:
                    counts["invalid_cache"] += 1
                continue
            if path in pending:
                counts["duplicate_revision"] += 1
                continue
            if len(pending) >= args.max_fetches:
                counts["fetch_deferred"] += 1
                continue
            pending.add(path)
            try:
                prepare_cache(cache, repo, head)
                counts["prepared"] += 1
            except (OSError, ValueError, subprocess.SubprocessError, http.client.HTTPException):
                counts["fetch_failed"] += 1
    if not args.output:
        print(json.dumps({"input": dict(counts), "runs": len(runs)}, indent=2))
        return int(bool(counts["fetch_failed"] or counts["fetch_deferred"] or counts["invalid_cache"]))
    args.output.mkdir(parents=True, exist_ok=False)
    ledger = args.output / "fp-ledger.jsonl"
    if args.ledger:
        shutil.copyfile(args.ledger, ledger)
    else:
        ledger.touch()
    for row in runs.values():
        prepared = cache_path(cache, row["repository"], row["commit"]) if cache else None
        path = prepared if prepared and prepared.is_dir() else registry.get(row["repository"])
        data = cached_sources(path, row["commit"], snapshot_only=args.snapshot_only) if path else {}
        receipt = observe({**row, **data, "snapshot_rules": ["api_contract"]})
        write_observation(ledger, receipt)
        counts["mode_" + receipt["source_mode"]] += 1
    report = {"input": dict(counts), "runs": len(runs), **weekly(ledger)}
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

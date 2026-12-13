"""Silent opt-in delta and snapshot evaluation joined by exact daily ledger identity."""
from __future__ import annotations

import argparse
import ast
from collections import Counter
from contextlib import closing
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from .delta import OPT_IN_DETECTORS, analyze_delta
from .shadow_snapshot import API_RULES, SNAPSHOT_DETECTORS
from .shadow_sources import MAX_FILES, MAX_SOURCE, MAX_TREE, allowed, cache_path, cached_sources


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


@lru_cache(maxsize=1)
def shadow_build():
    package = Path(__file__).resolve().parent
    return digest({p.name: hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
                   for p in sorted(package.glob("*.py")) if allowed(p.name)})


def report_text(value, limit):
    value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", " ", value).strip()
    return value if len(value) <= limit else value[:limit - 1] + "…"


def observe(snapshot):
    keys = ("repository", "commit", "mipcode_commit", "run_id")
    if any(not isinstance(snapshot.get(k), str) or not snapshot[k] for k in keys):
        raise ValueError("missing repository, revision, analyzer revision or run ID")
    if not re.fullmatch(r"[a-f0-9]{40}", snapshot["commit"]):
        raise ValueError("target needs a full Git revision")
    rows = []
    common = {k: snapshot[k] for k in keys}
    common["shadow_build"] = shadow_build()
    common["repository"] = common["repository"].lower()
    if ("before" in snapshot) != ("after" in snapshot):
        raise ValueError("incomplete source pair")
    paired = "before" in snapshot
    single = "files" in snapshot
    if single and paired:
        raise ValueError("supply a snapshot or a pair, not both")
    if paired and not re.fullmatch(r"[a-f0-9]{40}", snapshot.get("base_commit", "")):
        raise ValueError("source pair needs the base revision")
    rules = snapshot.get("snapshot_rules", ["api_contract"] if single else [])
    if not isinstance(rules, list) or any(rule not in SNAPSHOT_DETECTORS for rule in rules):
        raise ValueError("unqualified snapshot rule")
    head = snapshot.get("after" if paired else "files")
    if "openapi" in snapshot and (not isinstance(snapshot["openapi"], dict)
                                  or len(canonical(snapshot["openapi"]).encode()) > MAX_TREE):
        raise ValueError("expected bounded OpenAPI object")
    trees = {}
    partial = bool(snapshot.get("partial"))
    head_partial = bool(snapshot.get("head_partial", partial))
    for side in (("before", "after") if paired else ("files",) if single else ()):
        files = snapshot[side]
        if not isinstance(files, dict) or len(files) > MAX_FILES:
            raise ValueError("expected bounded Python paths mapped to source text")
        total = 0
        for path, code in files.items():
            if not isinstance(path, str) or not allowed(path) or not isinstance(code, str):
                raise ValueError("expected permitted Python paths mapped to source text")
            size = len(code.encode())
            total += size
            if size > MAX_SOURCE or total > MAX_TREE:
                raise ValueError("source byte limit exceeded")
            try:
                tree = ast.parse(code, path)
                if side != "before":
                    trees[path] = tree
            except (SyntaxError, ValueError, RecursionError):
                partial = True
                if side != "before":
                    head_partial = True
    status = "unevaluated" if not paired else "partial" if partial else "evaluated"
    coverage = {}
    found = []
    if paired:
        try:
            found.extend(analyze_delta(snapshot["before"], head, enable=OPT_IN_DETECTORS))
        except RecursionError:
            status = "partial"
    statuses = dict.fromkeys(OPT_IN_DETECTORS, status)
    if "api_contract" in rules:
        hits, counts = SNAPSHOT_DETECTORS["api_contract"](trees, snapshot.get("openapi"))
        coverage["api_contract"] = counts
        found.extend(hits)
        incomplete = head_partial or counts.get("unsupported") or counts.get("unmatched_operations")
        for rule in API_RULES:
            checked = counts.get("path_checks" if rule == "api_path_binding" else "contract_checks")
            if rule == "api_type":
                checked = checked or counts.get("path_type_checks")
            statuses[rule] = "unevaluated" if not checked else "partial" if incomplete else "evaluated"
    for rule, rule_status in sorted(statuses.items()):
        ids = set()
        for f in found:
            if f.detector != rule:
                continue
            identity = {"repository": common["repository"], "commit": common["commit"], "profile": "python",
                        "rule": rule, "path": f.path, "line": f.start_line, "end_line": max(f.start_line, f.end_line),
                        "symbol": report_text(f.symbol, 320),
                        "reason": report_text(" ".join(f.evidence), 1500) or "The selected rule identified a candidate at this location."}
            ids.add("lead_" + digest(identity)[:32])
        rows.append({**common, "rule": rule, "status": rule_status, "candidate_ids": sorted(ids),
                     "display_weight": 0, "advisory_bytes": 0})
    # Caller-provided snapshots are discarded once their reproducibility digest is recorded.
    return {"schema": 1, "input_sha256": digest(snapshot), "base_commit": snapshot.get("base_commit"),
            "head_sha256": digest(head) if head is not None else None,
            "source_mode": "pair" if paired else "snapshot" if single else "metadata",
            "snapshot_coverage": coverage,
            "coverage_note": snapshot.get("gap", "single snapshot" if single else
                                          status if paired else "no source pair"), "rows": rows}


def _receipt_level(receipt):
    """Legacy receipts have only delta rows and no HEAD digest."""
    if "source_mode" in receipt:
        return {"metadata": 0, "snapshot": 1, "pair": 2}[receipt["source_mode"]]
    if receipt.get("base_commit") or any(row["status"] != "unevaluated" for row in receipt["rows"]):
        return 2
    return 0


def write_observation(ledger, receipt):
    db_path = Path(ledger).with_name("shadow-observations.sqlite3")
    with closing(sqlite3.connect(db_path, timeout=30)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS observations(run_id TEXT, build TEXT, payload TEXT NOT NULL, PRIMARY KEY(run_id,build))")
        payload = canonical(receipt)
        run_id = receipt["rows"][0]["run_id"]
        build = receipt["rows"][0]["shadow_build"]
        db.execute("INSERT OR IGNORE INTO observations VALUES (?, ?, ?)", (run_id, build, payload))
        stored, = db.execute("SELECT payload FROM observations WHERE run_id=? AND build=?", (run_id, build)).fetchone()
        if stored != payload:
            old = json.loads(stored)
            previous = old["rows"][0]
            incoming = receipt["rows"][0]
            same = all(previous[k] == incoming[k] for k in ("repository", "commit", "mipcode_commit"))
            prior, current = _receipt_level(old), _receipt_level(receipt)
            # Retry with an empty cache still supplies no evidence. Preserve the first gap.
            if same and prior == current == 0:
                return db_path
            if same and prior == current and old.get("input_sha256") == receipt.get("input_sha256"):
                if old["rows"] == receipt["rows"]:
                    return db_path
            if prior and current and old.get("head_sha256") and receipt.get("head_sha256"):
                same = same and old["head_sha256"] == receipt["head_sha256"]
            if same and current > prior and all(row in receipt["rows"] for row in old["rows"]
                                                if row["status"] != "unevaluated"):
                db.execute("UPDATE observations SET payload=? WHERE run_id=? AND build=?", (payload, run_id, build))
                return db_path
            if same and current < prior:
                return db_path
            raise ValueError("conflicting snapshot for this immutable run ID")
    return db_path


def weekly(ledger):
    ledger = Path(ledger)
    reviews = {}
    for line in ledger.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        key = (r["run_id"], r["candidate_id"])
        if key in reviews and r != reviews[key]:
            raise ValueError("conflicting daily ledger entries")
        reviews[key] = r
    db_path = ledger.with_name("shadow-observations.sqlite3")
    reports = {}
    if db_path.exists():
        with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            for (payload,) in db.execute("SELECT payload FROM observations ORDER BY run_id, build"):
                for row in json.loads(payload)["rows"]:
                    key = (row["repository"], row["mipcode_commit"], row["shadow_build"], row["rule"])
                    stat = reports.setdefault(key, Counter())
                    stat[row["status"]] += 1
                    if row["status"] == "evaluated" and not row["candidate_ids"]:
                        stat["zero_hit_runs"] += 1
                    for cid in row["candidate_ids"]:
                        stat["silent_candidates"] += 1
                        r = reviews.get((row["run_id"], cid))
                        if r is None:
                            stat["no_feedback"] += 1
                            continue
                        if (str(r["repository"]).lower() != row["repository"] or r["commit"] != row["commit"]
                                or r["mipcode_commit"] != row["mipcode_commit"] or r["rule"] != row["rule"]):
                            raise ValueError("ledger review identity conflicts with observation")
                        disposition = r["disposition"]
                        stat[disposition if disposition in ("verified", "false_positive", "waived", "held")
                             else "other_review"] += 1
    groups = []
    for (repo, rev, build, rule), counts in sorted(reports.items()):
        n = counts["verified"] + counts["false_positive"]
        groups.append({"repository": repo, "mipcode_commit": rev, "shadow_build": build, "rule": rule, **counts,
                       "reviewed_precision": counts["verified"] / n if n else None,
                       "advisory_bytes": 0, "display_weight": 0})
    return {"ledger_rows": len(reviews), "groups": groups, "advisory_bytes": 0}


def cached_pair(checkout, head):
    """Compatibility API retaining a gap when only HEAD is available."""
    data = cached_sources(checkout, head)
    return {"gap": data["gap"]} if "gap" in data else data


def record_daily_run(ledger, directory, detail):
    """Sidecar adapter. The daily run owns identity. A pinned pair is optional."""
    run, report = detail.get("run") or {}, detail.get("report") or {}
    for group, fields in (("target", ("repository", "commit", "profile", "directory")),
                          ("tool", ("mipcode_commit",))):
        left, right = run.get(group) or {}, report.get(group) or {}
        if any(left[k] != right[k] for k in fields if k in left and k in right):
            raise ValueError("daily run and report identity disagree")
    if run.get("id") and report.get("run_id") and run["id"] != report["run_id"]:
        raise ValueError("daily run and report identity disagree")
    target = run.get("target") or report.get("target") or {}
    tool = run.get("tool") or report.get("tool") or {}
    if target.get("profile") not in ("python", "auto") or target.get("directory"):
        return
    run_id = run.get("id") or report.get("run_id") or ""
    if not re.fullmatch(r"scan_[a-f0-9]{32}", run_id):
        raise ValueError("invalid daily run ID")
    meta = {"repository": target["repository"], "commit": target["commit"], "run_id": run_id,
            "mipcode_commit": tool["mipcode_commit"]}
    pair = Path(directory) / (run_id + ".json")
    snapshot = json.loads(pair.read_bytes()) if pair.is_file() else meta
    registry = Path(directory) / "checkouts.json"
    if not pair.is_file():
        checkout = cache_path(directory, meta["repository"], meta["commit"])
        if not checkout.is_dir():
            checkout = json.loads(registry.read_bytes()).get(meta["repository"].lower()) if registry.is_file() else None
        if checkout:
            snapshot = {**meta, **cached_sources(checkout, meta["commit"])}
    if any(snapshot.get(k) != v for k, v in meta.items()):
        raise ValueError("source pair does not match this daily run")
    if "after" in snapshot or "files" in snapshot:
        snapshot.setdefault("snapshot_rules", ["api_contract"])
    write_observation(ledger, observe(snapshot))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("observe", "weekly", "mutants"))
    parser.add_argument("--ledger", type=Path)
    parser.add_argument("--snapshot", type=Path)
    args = parser.parse_args(argv)
    if args.action == "mutants":
        from .precision_controls import evaluate_mutants
        score = evaluate_mutants()
        print(json.dumps(score, indent=2))
        return int(not score["all_passed"])
    if not args.ledger or (args.action == "observe" and not args.snapshot):
        parser.error("specify --ledger and, for observe, --snapshot")
    if args.action == "weekly":
        print(json.dumps(weekly(args.ledger), indent=2))
    else:
        write_observation(args.ledger, observe(json.loads(args.snapshot.read_bytes())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

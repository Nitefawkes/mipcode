"""Silent opt-in delta evaluation joined to reviewed observations by ledger identity."""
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
import subprocess

from .delta import OPT_IN_DETECTORS, analyze_delta


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


@lru_cache(maxsize=1)
def shadow_build():
    package = Path(__file__).resolve().parent
    return digest({p.name: hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
                   for p in sorted(package.glob("*.py"))})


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
    status = "unevaluated" if not paired else "partial" if snapshot.get("partial") else "evaluated"
    found = []
    if paired:
        if not re.fullmatch(r"[a-f0-9]{40}", snapshot.get("base_commit", "")):
            raise ValueError("source pair needs the base revision")
        for side in ("before", "after"):
            files = snapshot[side]
            if not isinstance(files, dict) or any(not isinstance(k, str) or not isinstance(v, str)
                                                 or not k.endswith((".py", ".pyi")) for k, v in files.items()):
                raise ValueError("expected Python paths mapped to source text")
            # analyze_delta may abstain on parse failures. Do not count these
            # snapshots as fully evaluated zero-hit opportunities.
            for path, code in files.items():
                try:
                    ast.parse(code, path)
                except (SyntaxError, ValueError):
                    status = "partial"
        found = analyze_delta(snapshot["before"], snapshot["after"], enable=OPT_IN_DETECTORS)
    for rule in sorted(OPT_IN_DETECTORS):
        ids = set()
        for f in found:
            if f.detector != rule:
                continue
            identity = {"repository": common["repository"], "commit": common["commit"], "profile": "python",
                        "rule": rule, "path": f.path, "line": f.start_line, "end_line": max(f.start_line, f.end_line),
                        "symbol": report_text(f.symbol, 320),
                        "reason": report_text(" ".join(f.evidence), 1500) or "The selected rule identified a candidate at this location."}
            ids.add("lead_" + digest(identity)[:32])
        rows.append({**common, "rule": rule, "status": status, "candidate_ids": sorted(ids),
                     "display_weight": 0, "advisory_bytes": 0})
    # Caller-provided snapshots are discarded once their reproducibility digest is recorded.
    return {"schema": 1, "input_sha256": digest(snapshot), "base_commit": snapshot.get("base_commit"),
            "coverage_note": snapshot.get("gap", "no source pair" if not paired else status), "rows": rows}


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
            previous = json.loads(stored)["rows"][0]
            incoming = receipt["rows"][0]
            same = all(previous[k] == incoming[k] for k in ("repository", "commit", "mipcode_commit"))
            if same and previous["status"] == "unevaluated" and incoming["status"] != "unevaluated":
                db.execute("UPDATE observations SET payload=? WHERE run_id=? AND build=?", (payload, run_id, build))
                return db_path
            if same and incoming["status"] == "unevaluated" and previous["status"] != "unevaluated":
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
    """Read a locally supplied Git object database. Require an unambiguous parent."""
    if not re.fullmatch(r"[a-f0-9]{40}", head):
        raise ValueError("target needs a full Git revision")
    def git(*args, data=None):
        return subprocess.run(["git", "--no-lazy-fetch", "-C", str(checkout), *args], input=data,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True).stdout
    try:
        ancestry = git("rev-list", "--parents", "-n", "1", head).decode().split()
        if len(ancestry) != 2:
            return {"gap": "root, shallow or merge revision"}
        _, base = ancestry
        pair = {"base_commit": base, "partial": False}
        for key, ref in (("before", base), ("after", head)):
            files = {}
            selected = []
            total = 0
            for record in git("ls-tree", "-r", "-l", "-z", ref).split(b"\0"):
                if not record:
                    continue
                info, rawpath = record.split(b"\t", 1)
                if not rawpath.endswith((b".py", b".pyi")):
                    continue
                mode, kind, oid, size = info.split()
                if mode not in (b"100644", b"100755") or kind != b"blob" or int(size) > 512_000 or total + int(size) > 8_000_000 or len(selected) >= 2000:
                    pair["partial"] = True
                    continue
                try:
                    path = rawpath.decode()
                except UnicodeError:
                    pair["partial"] = True
                    continue
                total += int(size)
                selected.append((path, oid, int(size)))
            if selected:
                blobs = git("cat-file", "--batch", data=b"".join(oid + b"\n" for _, oid, _ in selected))
                offset = 0
                for path, oid, size in selected:
                    end = blobs.index(b"\n", offset)
                    if blobs[offset:end].split() != [oid, b"blob", str(size).encode()]:
                        return {"gap": "incomplete cached source objects"}
                    try:
                        files[path] = blobs[end + 1:end + 1 + size].decode("utf-8-sig")
                    except UnicodeError:
                        pair["partial"] = True
                    offset = end + size + 2
            pair[key] = files
        return pair
    except (FileNotFoundError, subprocess.CalledProcessError):
        return {"gap": "cached revision unavailable"}


def record_daily_run(ledger, directory, detail):
    """Sidecar adapter. The daily run owns identity. A pinned pair is optional."""
    run, report = detail.get("run") or {}, detail.get("report") or {}
    target = run.get("target") or report.get("target") or {}
    tool = run.get("tool") or report.get("tool") or {}
    if target.get("profile") not in ("python", "auto"):
        return
    run_id = run.get("id") or report.get("run_id") or ""
    if not re.fullmatch(r"scan_[a-f0-9]{32}", run_id):
        raise ValueError("invalid daily run ID")
    meta = {"repository": target["repository"], "commit": target["commit"], "run_id": run_id,
            "mipcode_commit": tool["mipcode_commit"]}
    pair = Path(directory) / (run_id + ".json")
    snapshot = json.loads(pair.read_bytes()) if pair.is_file() else meta
    registry = Path(directory) / "checkouts.json"
    if not pair.is_file() and registry.is_file():
        checkout = json.loads(registry.read_bytes()).get(meta["repository"].lower())
        if checkout:
            snapshot = {**meta, **cached_pair(checkout, meta["commit"])}
    if any(snapshot.get(k) != v for k, v in meta.items()):
        raise ValueError("source pair does not match this daily run")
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

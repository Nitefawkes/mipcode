"""Score the four pinned runs against the existing commit and exact-site labels."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "results/sink_qualification"
REVISIONS = {"parent": "dfb9674", "candidate": "9318cf7", "followup": "05e6e42", "main": "c119040"}


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def score():
    manifest = ROOT / "experiments/two_stage_sieve/data/ground_truth.json"
    truth = json.loads(manifest.read_bytes())
    labels = {}
    for file in sorted((ROOT / "results/held_out").rglob("adjudication.json")):
        data = json.loads(file.read_bytes())
        for r in data if isinstance(data, list) else data["sites"]:
            key = (r["repository"], r["commit"], r["detector"], r["site_path"], r["site_line"],
                   r["changed_symbol"], r["tool_message"])
            if key in labels and labels[key] != r["final_label"]:
                raise ValueError("Conflicting archived labels")
            labels[key] = r["final_label"]
    baseline = None
    results = {}
    for arm, rev in REVISIONS.items():
        src = json.loads((OUT / (arm + ".json")).read_bytes())
        assert src["manifest_sha256"] == hashlib.sha256(manifest.read_bytes()).hexdigest()
        rev = git("rev-parse", rev).decode().strip()
        for filename, digest in src["engine_source_sha256"].items():
            blob = git("show", f"{rev}:src/mipdelta/{filename}").replace(b"\r\n", b"\n")
            assert hashlib.sha256(blob).hexdigest() == digest
        rows = src["rows"]
        assert len(rows) == len(truth) == 67
        assert {r["repo"] + ":" + r["commit"][:12] for r in rows} == set(truth)
        sites = set()
        flagged = Counter()
        for r in rows:
            assert truth[r["repo"] + ":" + r["commit"][:12]]["commit_label"] == r["label"]
            if r["sites"]:
                flagged[r["label"]] += 1
            for f in r["sites"]:
                sites.add((r["repo"], r["commit"][:12], f["detector"], f["path"], f["line"],
                           f["symbol"], "; ".join(f["evidence"])))
        if baseline is None:
            baseline = sites
        lost = baseline - sites
        results[arm] = {"revision":rev, "flagged_commits_by_label":dict(flagged),
                        "unique_findings":len(sites),
                        "matched_site_labels":dict(Counter(labels.get(k, "unmatched") for k in sites)),
                        "removed_from_parent_by_label":dict(Counter(labels.get(k, "unmatched") for k in lost)),
                        "added_to_parent":len(sites - baseline),
                        "lost_known_omissions":[list(k) for k in sorted(lost) if labels.get(k) == "real_omission"]}
    for arm, measured in results.items():
        measured["known_omission_regression"] = bool(measured["lost_known_omissions"])
    result = {"cohort":"previously used calibration", "untouched_holdout_commits_scored":0,
              "promotion_decision":"hold", "deployed_runtime_verified":False,
              "impact_or_payout_evidence":None,
              "cases_by_label": dict(Counter(r["commit_label"] for r in truth.values())), "runs":results}
    (OUT / "summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    score()

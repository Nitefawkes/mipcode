"""Controlled pragma edits to one real historical pytest file; never execute OSS."""
import json
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / "src"))
from mipdelta import analyze_delta, audit_workspace

repo = Path(sys.argv[1])
commit = "58d8b55beb7b"
path = "src/_pytest/assertion/_compare_set.py"
git = ["git", f"--git-dir={repo}"]
sha = subprocess.check_output([*git, "rev-parse", commit], text=True).strip()
def file_at(rev):
    return subprocess.check_output([*git, "cat-file", "blob", rev + ":" + path]).decode("utf-8")

assert not subprocess.check_output([*git, "ls-tree", sha + "^", "--", path])
after = file_at(sha)
marker = "    explanation = _compare_gte_set(left, right, highlighter)"
assert after.count(marker) == 1
rows = []
for variant, prefix in [
    ("original", ""), ("named_comment", "    # mip-delta: ignore(verbose)\n"),
    ("other_name", "    # mip-delta: ignore(unrelated)\n"),
    ("string", '    "# mip-delta: ignore(verbose)"\n'),
]:
    source = {path: after.replace(marker, prefix + marker)}
    for mode, findings in (("diff", analyze_delta({}, source)), ("cold", audit_workspace(source))):
        hits = sorted(f.symbol for f in findings if f.detector == "delegating_wrapper_review"
                      and f.symbol in {"_compare_gt_set", "_compare_lt_set"})
        expected = ["_compare_lt_set"] if variant == "named_comment" else ["_compare_gt_set", "_compare_lt_set"]
        if hits != expected:
            raise RuntimeError(f"{variant}/{mode}: {hits} differs from {expected}")
        rows.append({"variant":variant, "mode":mode, "wrapper_hits":hits})
print(json.dumps({"scope":"historical one-file slice with controlled after-side edits", "commit":sha,
                  "path":path,"rows":rows},indent=2))

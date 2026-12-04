"""Replay one pinned analyzer on the pre-existing, labeled N=67 calibration cohort."""
import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", type=Path)
    parser.add_argument("bare_repos", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    manifest = root / "experiments/two_stage_sieve/data/ground_truth.json"
    labels = json.loads(manifest.read_bytes())
    sys.path.insert(0, str(args.engine.resolve() / "experiments/history_replay"))
    from replay_history import FactCache, GitReader, analyze, is_support_path, is_test_path

    class BareReader(GitReader):
        def __init__(self, repo):
            self.command = ["git", f"--git-dir={repo}"]
            self.env = dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
            self._batch = subprocess.Popen([*self.command, "cat-file", "--batch"], env=self.env,
                                           stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            self._texts = {}
            self._trees = {}

        def _run(self, *args):
            return subprocess.check_output([*self.command, *args], env=self.env)

        def _blob_text(self, blob):
            text = super()._blob_text(blob)
            if text is None:
                # The historical reader also returns None for missing objects. Require
                # the object to exist before accepting its non-UTF-8 exclusion.
                self._run("cat-file", "-e", blob)
            return text

    repos = defaultdict(list)
    for key in labels:
        repo, short = key.split(":")
        repos[repo].append(short)
    rows = []
    for repo, commits in sorted(repos.items()):
        reader = BareReader(args.bare_repos / repo)
        cache = FactCache()
        try:
            for short in commits:
                sha, parent = reader._run("rev-parse", short, short + "^").decode().splitlines()
                cross, hits = analyze(reader, cache, parent, sha)
                sites = [{"detector": f.detector, "path": f.path, "line": f.start_line,
                          "symbol": f.symbol, "anchor": anchor, "evidence": list(f.evidence)} for f, anchor in hits
                         if not is_test_path(f.path) and not is_support_path(f.path)]
                rows.append({"repo": repo, "commit": sha, "parent": parent, "cross_file": cross,
                             "label": labels[repo + ":" + short]["commit_label"], "sites": sites})
        finally:
            reader.close()
        print(repo, len(commits), flush=True)
    assert len(rows) == len(labels) == 67
    artifact = {"manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
                "engine_source_sha256": {p.name: hashlib.sha256(p.read_text(encoding="utf-8").encode()).hexdigest()
                  for p in sorted((args.engine / "src/mipdelta").glob("*.py"))}, "rows": rows}
    args.output.write_text(json.dumps(artifact, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    run()

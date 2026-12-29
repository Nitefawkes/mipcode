"""
mipdelta.cli — Command-line interface for MipCode v2 Post-Write & Post-Test Contract Delta Guard.

Supports these modes:
1. Single-file candidate check:
   mip-delta --root . --write-path pkg/mod.py --candidate-file /tmp/new_mod.py
2. Drop-in Git / Agent Post-Edit Hook (zero output when clean, <=250B advisory on contract drift):
   mip-delta --check-git [--base-ref HEAD] [--root .] [--runtime-dir .mipdelta/runtime]
3. Monitored Pytest Runner + Post-Test [rt-obs] Delta Check (Python 3.12 sys.monitoring):
   mip-delta --run-pytest [--pytest-args "-q"] [--base-ref HEAD] [--root .]
4. Obligation ledger across repeated checks (report new sites once, list what is still open):
   mip-delta --check-git --ledger .mipdelta/ledger.json [--open]
   mip-delta --waive ID --reason TEXT --ledger .mipdelta/ledger.json
5. Agent hooks reading a JSON hook event on stdin:
   mip-delta --hook agent-post-edit | agent-stop
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from . import __version__
from .anchor import audit_anchor_workspace, strip_rust_comments_and_strings
from .cache import FactCache
from .delta import (
    OPT_IN_DETECTORS,
    _GENERIC_CLIENT_METHOD_NAMES,
    _GENERIC_MODULE_STEMS,
    _is_audit_excluded_path,
    _parameter_map,
    analyze_changed_only,
    analyze_delta,
    audit_index,
    confidence_tier_counts,
    filter_findings_by_confidence,
    format_advisory,
    is_vendored_path,
    rank_findings,
    summarize_actual_delta,
)
from .facts import module_name
from .ledger import (
    LedgerUpdate,
    Obligation,
    ObligationLedger,
    enclosing_function,
    format_open_obligations,
    format_thrash_advisory,
)
from .model import FileFacts, Finding, ObservedCallEdge, SourceFile
from .monitoring import load_runtime_edges as _load_runtime_edges
from .resolve import _absolute_module, build_index
from .review import (
    ReviewError,
    ReviewResult,
    _is_test_or_support,
    format_review_advisory,
    review_findings,
    unified_diff_for_pair,
)
from .rust_audit import RustAstUnavailableError, audit_rust_workspace_with_diagnostics
from .session import DeltaSession
from .solidity import analyze_solidity_delta, audit_solidity_workspace, strip_comments_and_strings
from .solidity_fork import analyze_solidity_fork_diff
from .stubs import parse_stub_tree

_SKIP_DIRS = {"__pycache__", "venv", ".venv", "build", "dist", "node_modules"}
_CONFIG_EXTENSIONS = frozenset({".gin", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".json"})
_TEMPLATE_EXTENSIONS = frozenset({".html", ".htm", ".jinja", ".jinja2", ".j2", ".djhtml", ".mako"})
_CONFIG_LOCKFILES = frozenset(
    {"package-lock.json", "poetry.lock", "pipfile.lock", "composer.lock", "cargo.lock"}
)
_SECRET_NAME_TOKENS = ("secret", "token", "credential", "password", "private")


class AnalysisError(ValueError):
    """The CLI could not complete the requested comparison."""


class _CheckingCache(FactCache):
    """Fail on unparsable sources under review; record and skip other unparsable files.

    Repositories carry templates, legacy scripts, and deliberately invalid fixtures.
    Those files contribute no facts, and they must not hide a result for the change.
    """

    def __init__(self, required_paths: Iterable[str] = ()) -> None:
        super().__init__()
        self._required = {self.normalize_path(path) for path in required_paths}
        self.skipped: set[str] = set()

    def load_source(self, source: SourceFile, *, prior_facts: FileFacts | None = None) -> FileFacts:
        facts = super().load_source(source, prior_facts=prior_facts)
        if facts.parse_error is not None:
            path = self.normalize_path(source.path)
            if path in self._required:
                raise AnalysisError(f"Cannot parse {source.path}: {facts.parse_error}")
            self.skipped.add(path)
        return facts


def _is_python_source(relative: str) -> bool:
    return (
        relative.endswith((".py", ".pyi"))
        and not any(part.startswith(".") or part in _SKIP_DIRS for part in relative.split("/"))
        and not is_vendored_path(relative)
    )


def _decode_source(path: str, data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AnalysisError(f"Cannot decode {path} as UTF-8 at byte {exc.start}") from exc


def _check_source_syntax(path: str, text: str) -> None:
    # Compilation also catches invalid constructs accepted by ast.parse, such as
    # duplicate parameter names. It does not execute the source.
    try:
        compile(text, path, "exec", dont_inherit=True)
    except SyntaxError as exc:
        raise AnalysisError(f"Cannot parse {path}: {exc.msg} at line {exc.lineno}") from exc


def _read_sources(root: Path, paths: Iterable[str]) -> dict[str, str]:
    files: dict[str, str] = {}
    for name in sorted(paths):
        path = root / name
        if path.is_file():
            files[name] = _decode_source(name, path.read_bytes())
    return files


def _load_python_tree(root: Path) -> dict[str, str]:
    paths = (path.relative_to(root).as_posix() for path in root.rglob("*.py*"))
    return _read_sources(root, (path for path in paths if _is_python_source(path)))


def _is_safe_noncode_path(
    relative: str,
    extensions: frozenset[str],
    *,
    skip_names: frozenset[str] = frozenset(),
) -> bool:
    parts = relative.split("/")
    if any(part.startswith(".") or part in _SKIP_DIRS for part in parts) or is_vendored_path(relative):
        return False
    if any(part in {"tests", "test", "fixtures"} for part in parts[:-1]):
        return False
    low_name = parts[-1].lower()
    if low_name in skip_names:
        return False
    if any(tok in low_name for tok in _SECRET_NAME_TOKENS):
        return False
    return Path(low_name).suffix in extensions


def _load_noncode_files(
    root: Path,
    extensions: frozenset[str],
    *,
    skip_names: frozenset[str] = frozenset(),
    max_files: int = 256,
    max_bytes: int = 65_536,
) -> dict[str, str]:
    if not root.is_dir():
        return {}
    loaded: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if len(loaded) >= max_files:
            break
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if not _is_safe_noncode_path(rel, extensions, skip_names=skip_names):
            continue
        try:
            raw = p.read_bytes()
            if len(raw) > max_bytes:
                continue
            loaded[rel] = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
    return loaded


def _is_safe_config_path(relative: str) -> bool:
    return _is_safe_noncode_path(relative, _CONFIG_EXTENSIONS, skip_names=_CONFIG_LOCKFILES)


def _load_config_files(
    root: Path, *, max_files: int = 256, max_bytes: int = 65_536
) -> dict[str, str]:
    """Load bounded non-secret config files (.gin, .yaml, .toml, etc.) for proof corroboration."""
    return _load_noncode_files(
        root, _CONFIG_EXTENSIONS, skip_names=_CONFIG_LOCKFILES, max_files=max_files, max_bytes=max_bytes
    )


def _is_safe_template_path(relative: str) -> bool:
    return _is_safe_noncode_path(relative, _TEMPLATE_EXTENSIONS)


def _load_template_files(
    root: Path, *, max_files: int = 256, max_bytes: int = 131_072
) -> dict[str, str]:
    """Load bounded non-secret HTML/Jinja2 template files for dynamic attribute-read checks."""
    return _load_noncode_files(root, _TEMPLATE_EXTENSIONS, max_files=max_files, max_bytes=max_bytes)


def _snapshot_coverage(
    files_scanned: int,
    skipped_count: int,
    *,
    config_files_scanned: int | None = None,
    template_files_scanned: int | None = None,
) -> dict[str, Any]:
    partial = skipped_count > 0
    total = files_scanned + skipped_count
    badge = (
        f"Partial snapshot ({files_scanned}/{total} files)"
        if partial
        else f"Complete snapshot ({files_scanned} files)"
    )
    out: dict[str, Any] = {
        "files_scanned": files_scanned,
        "skipped_count": skipped_count,
        "partial_snapshot": partial,
        "badge": badge,
    }
    if config_files_scanned is not None:
        out["config_files_scanned"] = config_files_scanned
    if template_files_scanned is not None:
        out["template_files_scanned"] = template_files_scanned
    return out


def _check_stubs(files: dict[str, str], cache: FactCache) -> dict[str, str]:
    stubs = {path: text for path, text in files.items() if path.endswith(".pyi")}
    for path, text in stubs.items():
        cache.load(path, text)
    return stubs


def _git(root: Path, *args: str) -> bytes:
    proc = subprocess.run(
        ["git", "--literal-pathspecs", *args], cwd=root, capture_output=True, check=False
    )
    if proc.returncode:
        detail = proc.stderr.decode("utf-8", errors="replace").strip()
        raise AnalysisError(f"Git {args[0]} failed in {root}: {detail or proc.returncode}")
    return proc.stdout


def _git_baseline(root: Path, base_ref: str) -> tuple[Path, str]:
    top = Path(os.fsdecode(_git(root, "rev-parse", "--show-toplevel").rstrip(b"\r\n"))).resolve()
    if not root.is_relative_to(top):
        raise AnalysisError(f"Git worktree {top} does not contain {root}")
    try:
        commit = _git(top, "rev-parse", "--verify", "--end-of-options", f"{base_ref}^{{commit}}")
    except AnalysisError as exc:
        raise AnalysisError(f"Invalid Git baseline {base_ref!r}: {exc}") from exc
    return top, commit.decode("ascii").strip()


def _resolve_merge_base(root: Path, base_ref: str | None = None) -> tuple[Path, str]:
    top = Path(os.fsdecode(_git(root, "rev-parse", "--show-toplevel").rstrip(b"\r\n"))).resolve()
    if not root.is_relative_to(top):
        raise AnalysisError(f"Git worktree {top} does not contain {root}")
    if base_ref is not None:
        raw = _git(top, "merge-base", "HEAD", base_ref)
        return top, raw.decode("ascii").strip()
    if _commit_exists(top, "MERGE_HEAD"):
        raw = _git(top, "merge-base", "HEAD", "MERGE_HEAD")
        return top, raw.decode("ascii").strip()
    if _commit_exists(top, "HEAD^2"):
        raw = _git(top, "merge-base", "HEAD^1", "HEAD^2")
        return top, raw.decode("ascii").strip()
    raise AnalysisError(
        "Cannot resolve merge parents: not in an active merge (MERGE_HEAD) and HEAD is not a merge commit "
        "(HEAD^2); pass --base-ref <branch> to specify the branch being merged."
    )


def _git_paths(output: bytes) -> set[str]:
    return {os.fsdecode(path) for path in output.split(b"\0") if path}


def _git_python_paths(root: Path, top: Path, *args: str) -> set[str]:
    scope = root.relative_to(top)
    pathspec = [scope.as_posix()] if root != top else []
    paths = _git_paths(_git(top, *args, "--", *pathspec))
    return {
        path for path in paths if _is_python_source(Path(path).relative_to(scope).as_posix())
    }


def _reconstruct_git_baseline(
    top: Path, commit: str, after_files: dict[str, str], changed_paths: list[str]
) -> dict[str, str]:
    before_files = dict(after_files)
    # Determine absence from the tree separately from a failure to read a known blob.
    baseline_paths = _git_paths(_git(top, "ls-tree", "-r", "--name-only", "-z", commit))
    for path in changed_paths:
        if path in baseline_paths:
            before_files[path] = _decode_source(path, _git(top, "show", f"{commit}:{path}"))
        else:
            before_files.pop(path, None)
    return before_files


def _note_skipped(skipped: list[str], as_json: bool) -> None:
    # JSON callers read the list from the payload. Text mode keeps stdout for the advisory.
    if skipped and not as_json:
        shown = ", ".join(skipped[:3]) + (f" (+{len(skipped) - 3})" if len(skipped) > 3 else "")
        print(f"mip-delta: skipped {len(skipped)} unparsable unchanged file(s): {shown}", file=sys.stderr)


def _report_error(error: Exception, as_json: bool) -> int:
    if as_json:
        print(json.dumps({"status": "error", "error": str(error)}))
    else:
        print(f"mip-delta: {error}", file=sys.stderr)
    return 2


@dataclass
class _GitCheck:
    changed_paths: list[str]
    findings: list[Finding]
    skipped: list[str]
    runtime_edges: list[ObservedCallEdge]
    anchor_for: Callable[[Finding], str]
    # True when the whole workspace was read; False when the changed files were enough.
    workspace_parsed: bool = False
    after_files: Mapping[str, str] = field(default_factory=dict)
    cache: FactCache | None = None
    before_changed_facts: Mapping[str, FileFacts | None] = field(default_factory=dict)
    after_changed_facts: Mapping[str, FileFacts] = field(default_factory=dict)


def _git_grep_paths(
    top: Path,
    scope: Path,
    all_paths: set[str],
    patterns: Iterable[str],
    *,
    word_boundary: bool,
) -> set[str] | None:
    """Run `git grep -l -F -z -f -` over `scope`, returning matching paths in `all_paths` or None on error."""
    cleaned = sorted({p for p in patterns if p})
    if not cleaned:
        return set()
    cmd = ["git", "--literal-pathspecs", "grep", "-l", "-F"]
    if word_boundary:
        cmd.append("-w")
    cmd.extend(["-z", "-f", "-"])
    if scope != Path("."):
        cmd.extend(["--", scope.as_posix()])
    payload = ("\n".join(cleaned) + "\n").encode("utf-8")
    proc = subprocess.run(cmd, cwd=top, input=payload, capture_output=True, check=False)
    if proc.returncode == 1:
        return set()
    if proc.returncode != 0:
        return None
    return {p for p in _git_paths(proc.stdout) if p in all_paths}


def _select_targeted_workspace_paths(
    root: Path,
    top: Path,
    all_paths: set[str],
    changed_paths: list[str],
    before_changed_facts: Mapping[str, FileFacts | None],
    after_changed_facts: Mapping[str, FileFacts],
) -> set[str] | None:
    """Select the sound subset of workspace Python files relevant to a large-repo diff.

    Returns None when git grep fails or matches >60% of the workspace (caller falls back to full load).
    """
    scope = root.relative_to(top)
    mod_to_paths: dict[str, list[str]] = {}
    for p in all_paths:
        mod_to_paths.setdefault(module_name(p), []).append(p)

    selected: set[str] = set(changed_paths)
    init_paths_to_expand: set[str] = set()
    grep_tokens: set[str] = set()
    def_patterns: set[str] = set()
    changed_class_names: set[str] = set()
    has_new_raises = False

    def _add_import_targets(ff: FileFacts) -> None:
        for raw_mod, sym in ff.imports.values():
            abs_mod = _absolute_module(raw_mod, ff.module) if raw_mod.startswith(".") else raw_mod
            if not abs_mod:
                continue
            for cand in (abs_mod, f"{abs_mod}.{sym}" if sym else ""):
                if cand and cand in mod_to_paths:
                    for mp in mod_to_paths[cand]:
                        if mp.endswith("/__init__.py") or mp == "__init__.py":
                            init_paths_to_expand.add(mp)
                        selected.add(mp)

    for p in changed_paths:
        parts = p.split("/")
        for i in range(1, len(parts)):
            init_p = "/".join(parts[:i]) + "/__init__.py"
            if init_p in all_paths:
                selected.add(init_p)
                init_paths_to_expand.add(init_p)
        stem = parts[-1].rsplit(".", 1)[0]
        if len(stem) >= 4 and stem.lower() not in _GENERIC_MODULE_STEMS:
            grep_tokens.add(stem)

    # 1-hop expansion of direct imports and parent __init__.py re-exports.
    for ff in after_changed_facts.values():
        _add_import_targets(ff)
    for ff in before_changed_facts.values():
        if ff is not None:
            _add_import_targets(ff)

    if init_paths_to_expand:
        init_sources = _read_sources(top, sorted(init_paths_to_expand - set(changed_paths)))
        init_cache = FactCache()
        for ipath, itext in init_sources.items():
            iff = init_cache.load(ipath, itext)
            if iff.parse_error is None:
                _add_import_targets(iff)

    for p in changed_paths:
        if p.endswith(".pyi"):
            continue
        old_ff = before_changed_facts.get(p)
        new_ff = after_changed_facts.get(p)
        if new_ff is not None:
            for cls in new_ff.classes.values():
                for base in cls.bases:
                    bshort = base.split(".")[-1]
                    if bshort and bshort != "object":
                        grep_tokens.add(bshort)
            for attr in new_ff.attr_loads:
                # Avoid exploding grep on common attributes; only track dropped private attrs below.
                _ = attr
        if old_ff is not None and new_ff is not None:
            for attr in old_ff.attr_loads - new_ff.attr_loads:
                if attr.startswith("_") and not attr.startswith("__"):
                    grep_tokens.add(attr)
        old_fns = old_ff.functions if old_ff and old_ff.parse_error is None else {}
        new_fns = new_ff.functions if new_ff and new_ff.parse_error is None else {}
        for qn in old_fns.keys() | new_fns.keys():
            old_fn = old_fns.get(qn)
            new_fn = new_fns.get(qn)
            if old_fn is None and new_fn is not None:
                if new_fn.class_qualname:
                    cshort = new_fn.class_qualname.split(".")[-1]
                    grep_tokens.add(cshort)
                    changed_class_names.add(cshort)
                    if new_fn.name != "__init__" and new_fn.name not in _GENERIC_CLIENT_METHOD_NAMES:
                        grep_tokens.add(new_fn.name)
                    if not new_fn.name.startswith("_") and any(
                        par.name not in {"self", "cls"}
                        and not par.name.startswith("_")
                        and par.name not in new_fn.local_name_reads
                        for par in new_fn.parameters
                    ):
                        def_patterns.add(f"def {new_fn.name}(")
                elif new_fn.name != "__init__":
                    grep_tokens.add(new_fn.name)
                for pname, attr in new_fn.self_param_attr_stores:
                    grep_tokens.add(attr)
                    grep_tokens.add(pname)
            elif new_fn is None and old_fn is not None:
                if old_fn.class_qualname:
                    cshort = old_fn.class_qualname.split(".")[-1]
                    grep_tokens.add(cshort)
                    changed_class_names.add(cshort)
                    if old_fn.name != "__init__" and old_fn.name not in _GENERIC_CLIENT_METHOD_NAMES:
                        grep_tokens.add(old_fn.name)
                else:
                    grep_tokens.add(old_fn.name)
            elif old_fn is not None and new_fn is not None:
                sig_changed = old_fn.parameters != new_fn.parameters or old_fn.is_async != new_fn.is_async
                ret_changed = (
                    old_fn.return_tuple_arities != new_fn.return_tuple_arities
                    or old_fn.has_explicit_none_return != new_fn.has_explicit_none_return
                )
                exc_added = bool(new_fn.raised_exceptions - old_fn.raised_exceptions)
                if exc_added:
                    has_new_raises = True
                stores_changed = old_fn.self_param_attr_stores != new_fn.self_param_attr_stores
                old_params_map = _parameter_map(old_fn)
                read_dropped = any(
                    par.name in old_params_map
                    and par.name not in {"self", "cls"}
                    and not par.name.startswith("_")
                    and par.name in old_fn.local_name_reads
                    and par.name not in new_fn.local_name_reads
                    for par in new_fn.parameters
                )
                orphaned_store = any(
                    attr == f"_{pname}"
                    and pname in old_fn.non_self_store_sunk_params
                    and pname not in new_fn.non_self_store_sunk_params
                    for pname, attr in new_fn.self_param_attr_stores
                )
                if sig_changed or ret_changed or exc_added or read_dropped or orphaned_store:
                    if new_fn.class_qualname:
                        cshort = new_fn.class_qualname.split(".")[-1]
                        grep_tokens.add(cshort)
                        changed_class_names.add(cshort)
                        if new_fn.name != "__init__" and new_fn.name not in _GENERIC_CLIENT_METHOD_NAMES:
                            grep_tokens.add(new_fn.name)
                        if read_dropped and not new_fn.name.startswith("_"):
                            def_patterns.add(f"def {new_fn.name}(")
                    else:
                        grep_tokens.add(new_fn.name)
                if stores_changed or orphaned_store:
                    for pname, attr in new_fn.self_param_attr_stores:
                        if attr == f"_{pname}" and (
                            (pname, attr) not in set(old_fn.self_param_attr_stores) or orphaned_store
                        ):
                            grep_tokens.add(attr)

    # Filter out single-char tokens or overly generic names from word-boundary grep.
    filtered_tokens = {
        tok
        for tok in grep_tokens
        if len(tok) >= 2 and tok not in _GENERIC_CLIENT_METHOD_NAMES and tok not in {"self", "cls", "init", "main"}
    }
    tok_hits = _git_grep_paths(top, scope, all_paths, filtered_tokens, word_boundary=True)
    if tok_hits is None:
        return None
    selected.update(tok_hits)

    if def_patterns:
        def_hits = _git_grep_paths(top, scope, all_paths, def_patterns, word_boundary=False)
        if def_hits is None:
            return None
        selected.update(def_hits)

    # Safety fallback when targeted set already covers most of the repo.
    if len(selected) > int(0.6 * len(all_paths)):
        return None

    # 1-hop expansion for subclasses of modified classes or callers of newly raising functions.
    if changed_class_names or has_new_raises:
        wave_paths = sorted(selected - set(changed_paths))
        wave_sources = _read_sources(top, wave_paths)
        wave_cache = FactCache()
        extra_tokens: set[str] = set()
        for wp, wtext in wave_sources.items():
            if wp.endswith(".pyi"):
                continue
            wff = wave_cache.load(wp, wtext)
            if wff.parse_error is not None:
                continue
            if changed_class_names:
                for cls in wff.classes.values():
                    if any(b.split(".")[-1] in changed_class_names for b in cls.bases):
                        if cls.name not in filtered_tokens and cls.name not in _GENERIC_CLIENT_METHOD_NAMES:
                            extra_tokens.add(cls.name)
            if has_new_raises:
                for c in wff.calls:
                    if c.owner_function and c.callee_name in filtered_tokens:
                        caller_leaf = c.owner_function.rsplit(".", 1)[-1]
                        if (
                            caller_leaf != "__init__"
                            and caller_leaf not in filtered_tokens
                            and caller_leaf not in _GENERIC_CLIENT_METHOD_NAMES
                        ):
                            extra_tokens.add(caller_leaf)
        if extra_tokens:
            extra_hits = _git_grep_paths(top, scope, all_paths, extra_tokens, word_boundary=True)
            if extra_hits is None:
                return None
            selected.update(extra_hits)
            if len(selected) > int(0.6 * len(all_paths)):
                return None

    return selected


def _collect_git_findings(
    root: Path,
    baseline: tuple[Path, str],
    runtime_dir: Path,
    *,
    local_first: bool = False,
    enable: Iterable[str] = (),
    _large_repo_threshold: int = 250,
) -> _GitCheck:
    """Compare the working tree with the baseline commit.

    With local_first, only the changed files are read unless one of them changes a
    contract that other files can depend on. Unchanged unparsable files are then not
    visited, so they are not listed as skipped.

    On large repositories (>= _large_repo_threshold Python files) without runtime
    edges, runs changed-only first and then scopes workspace loading via direct
    imports and `git grep` over delta symbols, falling back to full load when unsafe.
    """
    top, commit = baseline
    untracked = _git_python_paths(root, top, "ls-files", "--others", "--exclude-standard", "-z")
    changed = _git_python_paths(root, top, "diff", "--name-only", "-z", "--no-renames", commit)
    changed_paths = sorted(changed | untracked)
    runtime_edges = _load_runtime_edges(runtime_dir)
    if not changed_paths:
        return _GitCheck(changed_paths, [], [], runtime_edges, lambda finding: "")

    def checked(before: dict[str, str], after: dict[str, str]) -> None:
        for path in changed_paths:
            for files in (before, after):
                if path in files:
                    _check_source_syntax(path, files[path])

    def anchors(cache: FactCache, after: dict[str, str]) -> Callable[[Finding], str]:
        def anchor_for(finding: Finding) -> str:
            text = after.get(finding.path)
            facts = cache.load(finding.path, text) if text is not None else None
            return enclosing_function(facts, finding.start_line)

        return anchor_for

    def _changed_fact_maps(
        cache: FactCache, before: Mapping[str, str], after: Mapping[str, str]
    ) -> tuple[dict[str, FileFacts | None], dict[str, FileFacts]]:
        py_changed = [p for p in changed_paths if not p.endswith(".pyi")]
        before_map = {p: (cache.load(p, before[p]) if p in before else None) for p in py_changed}
        after_map = {p: cache.load(p, after[p]) for p in py_changed if p in after}
        return before_map, after_map

    tracked: set[str] | None = None
    all_paths: set[str] | None = None
    if not local_first and not runtime_edges:
        tracked = _git_python_paths(root, top, "ls-files", "--cached", "-z")
        all_paths = tracked | untracked
    use_large_repo_targeting = (
        all_paths is not None and not runtime_edges and len(all_paths) >= _large_repo_threshold
    )

    if local_first or use_large_repo_targeting:
        after_changed = _read_sources(top, changed_paths)
        before_changed = _reconstruct_git_baseline(top, commit, after_changed, changed_paths)
        checked(before_changed, after_changed)
        cache = _CheckingCache(changed_paths)
        findings, needs_workspace = analyze_changed_only(
            {p: text for p, text in before_changed.items() if not p.endswith(".pyi")},
            {p: text for p, text in after_changed.items() if not p.endswith(".pyi")},
            cache=cache,
            enable=enable,
        )
        before_facts, after_facts = _changed_fact_maps(cache, before_changed, after_changed)
        if not needs_workspace:
            return _GitCheck(
                changed_paths,
                findings,
                [],
                runtime_edges,
                anchors(cache, after_changed),
                False,
                after_changed,
                cache,
                before_facts,
                after_facts,
            )
        if use_large_repo_targeting and all_paths is not None:
            targeted = _select_targeted_workspace_paths(
                root, top, all_paths, changed_paths, before_facts, after_facts
            )
            if targeted is not None:
                after_files = _read_sources(top, targeted)
                before_files = _reconstruct_git_baseline(top, commit, after_files, changed_paths)
                checked(before_files, after_files)
                t_cache = _CheckingCache(changed_paths)
                _check_stubs(before_files, t_cache)
                stubs = _check_stubs(after_files, t_cache)
                findings = analyze_delta(
                    {p: text for p, text in before_files.items() if not p.endswith(".pyi")},
                    {p: text for p, text in after_files.items() if not p.endswith(".pyi")},
                    cache=t_cache,
                    stub_files=stubs,
                    runtime_edges=runtime_edges,
                    enable=enable,
                    workspace_file_count=len(all_paths),
                )
                b_facts, a_facts = _changed_fact_maps(t_cache, before_files, after_files)
                return _GitCheck(
                    changed_paths,
                    findings,
                    sorted(t_cache.skipped),
                    runtime_edges,
                    anchors(t_cache, after_files),
                    True,
                    after_files,
                    t_cache,
                    b_facts,
                    a_facts,
                )

    if tracked is None or all_paths is None:
        tracked = _git_python_paths(root, top, "ls-files", "--cached", "-z")
        all_paths = tracked | untracked
    after_files = _read_sources(top, all_paths)
    before_files = _reconstruct_git_baseline(top, commit, after_files, changed_paths)
    checked(before_files, after_files)
    cache = _CheckingCache(changed_paths)
    _check_stubs(before_files, cache)
    stubs = _check_stubs(after_files, cache)
    findings = analyze_delta(
        {p: text for p, text in before_files.items() if not p.endswith(".pyi")},
        {p: text for p, text in after_files.items() if not p.endswith(".pyi")},
        cache=cache,
        stub_files=stubs,
        runtime_edges=runtime_edges,
        enable=enable,
    )
    before_facts, after_facts = _changed_fact_maps(cache, before_files, after_files)
    return _GitCheck(
        changed_paths,
        findings,
        sorted(cache.skipped),
        runtime_edges,
        anchors(cache, after_files),
        True,
        after_files,
        cache,
        before_facts,
        after_facts,
    )


def _finding_json(finding: Finding) -> dict[str, Any]:
    return {
        "detector": finding.detector,
        "symbol": finding.symbol,
        "path": finding.path,
        "start_line": finding.start_line,
        "end_line": finding.end_line,
        "confidence": finding.confidence,
        "resolution_source": finding.resolution_source,
        "evidence": list(finding.evidence),
        **({"value_surfaces": list(finding.value_surfaces)} if finding.value_surfaces else {}),
    }


def _obligation_json(item: Obligation) -> dict[str, Any]:
    row = {"id": item.id, **_finding_json(item.finding)}
    if item.waived is not None:
        row["waived"] = item.waived
    return row


def _load_ledger_file(path: Path) -> tuple[ObligationLedger, str | None]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ObligationLedger(), None
    except (OSError, json.JSONDecodeError) as exc:
        raise AnalysisError(f"Cannot read ledger {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise AnalysisError(f"Cannot read ledger {path}: expected a JSON object")
    base = data.get("base_commit")
    return ObligationLedger.from_dict(data.get("ledger") or {}), base if isinstance(base, str) else None


def _prepare_state_dir(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    if directory.name == ".mipdelta":
        ignore = directory / ".gitignore"
        if not ignore.exists():
            # Keep session state out of the user's Git status.
            ignore.write_text("*\n", encoding="utf-8")


def _save_ledger_file(path: Path, ledger: ObligationLedger, base_commit: str | None) -> None:
    _prepare_state_dir(path.parent)
    payload = {"schema": "mipdelta.ledger-file.v1", "base_commit": base_commit, "ledger": ledger.to_dict()}
    scratch = path.with_name(path.name + ".tmp")
    scratch.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(scratch, path)


def _events_path(ledger_path: Path) -> Path:
    """The append-only event log kept next to a ledger: X.json -> X.events.jsonl."""
    return ledger_path.with_name(ledger_path.stem + ".events.jsonl")


class _EventLog:
    """Buffer the events of one invocation and append them to the log in one write.

    Events carry names, paths and line numbers only, never source text or evidence.
    A failure to write is swallowed: the log must not change what a check returns.
    """

    def __init__(self, ledger_path: Path, *, session: str | None, base_commit: str | None, **common: Any) -> None:
        self.path = _events_path(ledger_path)
        self._common = {"invocation": uuid.uuid4().hex[:12], "session": session, "base_commit": base_commit, **common}
        self._rows: list[dict[str, Any]] = []

    def add(self, event: str, **fields: Any) -> None:
        stamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        self._rows.append({"event": event, "ts": stamp, **self._common, **fields})

    def obligations(self, event: str, items: Iterable[Obligation]) -> None:
        for item in items:
            finding = item.finding
            self.add(
                event,
                id=item.id,
                detector=finding.detector,
                symbol=finding.symbol,
                path=finding.path,
                line=finding.start_line,
                provenance=finding.resolution_source,
            )

    def run(self, source: str, wall_ms: float, update: LedgerUpdate, changed_paths: int, workspace_parsed: bool) -> None:
        self.add(
            "run",
            source=source,
            wall_ms=wall_ms,
            opened=len(update.opened),
            discharged=len(update.discharged),
            open=len(update.open),
            changed_paths=changed_paths,
            workspace_parsed=workspace_parsed,
        )

    def flush(self) -> None:
        rows, self._rows = self._rows, []
        if not rows:
            return
        try:
            text = "".join(json.dumps(row) + "\n" for row in rows)
            with open(self.path, "a", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        except Exception as exc:  # noqa: BLE001 - logging must never change the outcome
            _log_failure(exc)


def _log_failure(exc: BaseException) -> None:
    if os.environ.get("MIPDELTA_HOOK_DEBUG"):
        print(f"mip-delta event log: {exc}", file=sys.stderr)


def _relative_edit(edited: str, root: Path, top: Path) -> str | None:
    """The edited file relative to the top of the repository, or None outside it."""
    if not edited:
        return None
    path = Path(edited)
    try:
        return (path if path.is_absolute() else root / path).resolve().relative_to(top).as_posix()
    except (ValueError, OSError):
        return None


def _ledger_session(ledger_path: Path) -> str | None:
    match = re.fullmatch(r"ledger-(.+)\.json", ledger_path.name)
    return match.group(1) if match and ledger_path.parent.name == ".mipdelta" else None


def _git_prod_diff(
    top: Path, commit: str, prod_paths: list[str], after_files: Mapping[str, str]
) -> str:
    if not prod_paths:
        return ""
    tracked_set = _git_paths(_git(top, "ls-tree", "-r", "--name-only", "-z", commit))
    tracked_prod = [p for p in prod_paths if p in tracked_set]
    untracked_prod = [p for p in prod_paths if p not in tracked_set]
    chunks: list[str] = []
    if tracked_prod:
        raw = _git(top, "diff", "--no-ext-diff", "-U3", commit, "--", *tracked_prod).decode(
            "utf-8", errors="replace"
        )
        if raw.strip():
            chunks.append(raw.strip())
    for path in untracked_prod:
        diff = unified_diff_for_pair(path, None, after_files.get(path))
        if diff.strip():
            chunks.append(diff.strip())
    return "\n\n".join(chunks)


def _escape_github_property(value: str) -> str:
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A").replace(":", "%3A").replace(",", "%2C")


def _escape_github_data(value: str) -> str:
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _format_github_annotations(payload: Mapping[str, Any]) -> str:
    """Render findings as GitHub Actions ::warning workflow commands."""
    review = payload.get("review")
    if isinstance(review, Mapping) and review.get("verdict") == "suppress_false_alarm":
        return ""
    verdicts_by_key: dict[tuple[str, str, str], str] = {}
    reviews = payload.get("reviews")
    if isinstance(reviews, Iterable):
        for item in reviews:
            if isinstance(item, Mapping):
                key = (str(item.get("path", "")), str(item.get("symbol", "")), str(item.get("detector", "")))
                verdicts_by_key[key] = str(item.get("verdict", ""))
    lines: list[str] = []
    for item in payload.get("findings") or ():
        if not isinstance(item, Mapping):
            continue
        key = (str(item.get("path", "")), str(item.get("symbol", "")), str(item.get("detector", "")))
        if verdicts_by_key.get(key) == "PASS":
            continue
        path = _escape_github_property(key[0])
        start_line = max(1, int(item.get("start_line") or 1))
        end_line = max(start_line, int(item.get("end_line") or start_line))
        detector = _escape_github_property(key[2])
        symbol = key[1]
        evidence = "; ".join(str(e) for e in item.get("evidence") or ())
        confidence = str(item.get("confidence") or "").strip()
        base_msg = f"{symbol}: {evidence}" if evidence else symbol
        if confidence:
            base_msg = f"{base_msg} [confidence={confidence}]"
        message = _escape_github_data(base_msg)
        lines.append(
            f"::warning file={path},line={start_line},endLine={end_line},title=mip-delta ({detector})::{message}"
        )
    return "\n".join(lines)


def _emit_cli_output(
    output_format: str,
    payload: dict[str, Any],
    advisory_text: str,
    skipped: list[str],
) -> None:
    if output_format == "json":
        print(json.dumps(payload, indent=2))
    elif output_format == "github":
        annotations = _format_github_annotations(payload)
        if annotations:
            print(annotations)
    elif advisory_text:
        print(advisory_text)
    _note_skipped(skipped, output_format == "json")


def _apply_review_outcome(
    advisory: str,
    failing: bool,
    review_result: ReviewResult | None,
    *,
    show_open: bool = False,
) -> tuple[str, bool]:
    if review_result is None:
        return advisory, failing
    if review_result.suppressed:
        return (advisory if show_open else ""), False
    return format_review_advisory(advisory, review_result), failing


def _run_git_check(
    root: Path,
    base_ref: str,
    baseline: tuple[Path, str],
    runtime_dir: Path,
    max_bytes: int | None,
    output_format: str,
    fail_on_findings: bool,
    ledger_path: Path | None = None,
    show_open: bool = False,
    enable: Iterable[str] = (),
    source: str = "check-git",
    review: bool = False,
    review_model: str | None = None,
    min_confidence: str = "candidate",
) -> int:
    t0 = time.perf_counter()
    check = _collect_git_findings(root, baseline, runtime_dir, enable=enable)
    ranked, filtered_out = filter_findings_by_confidence(rank_findings(check.findings), min_confidence)
    ranked = tuple(ranked)
    advisory_budget = 250 if max_bytes is None else max_bytes
    reported = ranked
    ledger_rows: dict[str, list[dict[str, Any]]] = {}
    open_text = ""
    failing = bool(ranked)
    update: LedgerUpdate | None = None
    if ledger_path is not None:
        ledger, _ = _load_ledger_file(ledger_path)
        update = ledger.update(check.findings, check.anchor_for)
        _save_ledger_file(ledger_path, ledger, baseline[1])
        reported = tuple(rank_findings(item.finding for item in update.opened))
        ledger_rows = {
            "opened": [_obligation_json(item) for item in update.opened],
            "discharged": [_obligation_json(item) for item in update.discharged],
            "open": [_obligation_json(item) for item in update.open],
            "waived": [_obligation_json(item) for item in ledger.waived()],
            "reopened": [_obligation_json(item) for item in update.reopened],
            "thrashing": update.thrashing,
            "stalled_writes": update.stalled_writes,
        }
        open_text = format_open_obligations(
            update.open, max_bytes=600 if max_bytes is None else max_bytes, show_ids=True
        )
        failing = bool(update.open)
    actual_delta = summarize_actual_delta(
        check.before_changed_facts,
        check.after_changed_facts,
        opened=update.opened if update is not None else (),
        discharged=update.discharged if update is not None else (),
        open_obligations=update.open if update is not None else None,
        findings=ranked,
    )
    if update is not None and update.thrashing:
        advisory = format_thrash_advisory(
            update, max_bytes=600 if max_bytes is None else max_bytes, show_ids=True
        )
    else:
        advisory = format_advisory(reported, max_bytes=advisory_budget) if reported else ""
    if show_open:
        advisory = open_text
    review_result: ReviewResult | None = None
    if review and reported:
        prod_paths = [p for p in check.changed_paths if not _is_test_or_support(p)]
        test_paths = [p for p in check.changed_paths if _is_test_or_support(p)]
        after_sources = dict(check.after_files)
        for item in reported:
            if item.path not in after_sources and (baseline[0] / item.path).is_file():
                after_sources[item.path] = _decode_source(item.path, (baseline[0] / item.path).read_bytes())
        diff_text = _git_prod_diff(baseline[0], baseline[1], prod_paths, after_sources)
        review_result = review_findings(
            findings=reported,
            anchor_for=check.anchor_for,
            after_sources=after_sources,
            diff_text=diff_text,
            changed_test_files=test_paths,
            subject=f"working tree vs {base_ref}",
            model=review_model,
            cache=check.cache,
            actual_delta=actual_delta,
        )
        advisory, failing = _apply_review_outcome(advisory, failing, review_result, show_open=show_open)
    wall_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    payload: dict[str, Any] = {
        "base_ref": base_ref,
        "changed_paths": check.changed_paths,
        "skipped_unparsed_paths": check.skipped,
        "runtime_edges_loaded": len(check.runtime_edges),
        "advisory_text": advisory,
        "advisory_utf8_bytes": len(advisory.encode("utf-8")),
        "wall_ms": wall_ms,
        "min_confidence": min_confidence,
        "filtered_out_findings_count": filtered_out,
        "confidence_counts": confidence_tier_counts(ranked),
        "findings": [_finding_json(f) for f in ranked],
        "actual_delta": actual_delta,
        **ledger_rows,
    }
    if source == "check-merge":
        payload["mode"] = "check-merge"
        payload["merge_base"] = baseline[1]
    if review_result is not None:
        payload["review"] = review_result.to_dict()
    _emit_cli_output(output_format, payload, advisory, check.skipped)
    if ledger_path is not None and update is not None:
        try:
            log = _EventLog(ledger_path, session=_ledger_session(ledger_path), base_commit=baseline[1])
            log.obligations("opened", update.opened)
            log.obligations("discharged", update.discharged)
            log.run(source, wall_ms, update, len(check.changed_paths), check.workspace_parsed)
            log.flush()
        except Exception as exc:  # noqa: BLE001 - logging must never change the exit status
            _log_failure(exc)

    if fail_on_findings and failing:
        return 1
    return 0


def _load_snapshot_sources(root: Path) -> dict[str, str]:
    proc = subprocess.run(
        ["git", "--literal-pathspecs", "rev-parse", "--show-toplevel"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if proc.returncode == 0:
        top = Path(os.fsdecode(proc.stdout.rstrip(b"\r\n"))).resolve()
        if root.is_relative_to(top):
            tracked = _git_python_paths(root, top, "ls-files", "--cached", "-z")
            if top == root or tracked:
                untracked = _git_python_paths(root, top, "ls-files", "--others", "--exclude-standard", "-z")
                return _read_sources(top, tracked | untracked)
    return _load_python_tree(root)


def _run_audit_repo(
    root: Path,
    runtime_dir: Path,
    max_bytes: int | None,
    output_format: str,
    fail_on_findings: bool,
    *,
    review: bool = False,
    review_model: str | None = None,
    min_confidence: str = "candidate",
) -> int:
    t0 = time.perf_counter()
    files = _load_snapshot_sources(root)
    config_files = _load_config_files(root)
    template_files = _load_template_files(root)
    runtime_edges = _load_runtime_edges(runtime_dir)
    cache = _CheckingCache(())
    stubs = _check_stubs(files, cache)
    parsed_files: dict[str, FileFacts] = {}
    for path, text in files.items():
        if path.endswith(".pyi"):
            continue
        facts = cache.load(path, text)
        if facts.parse_error is None:
            parsed_files[path] = facts
    parsed_stubs = parse_stub_tree(stubs) if stubs else None
    index = build_index(parsed_files, stub_files=parsed_stubs, runtime_edges=runtime_edges)
    findings, candidate_calls_inspected = audit_index(
        index,
        include_local_read=review,
        incomplete_coverage=any(not _is_audit_excluded_path(p) for p in cache.skipped),
        config_files=config_files,
        template_files=template_files,
    )
    ranked_list, filtered_out = filter_findings_by_confidence(rank_findings(findings), min_confidence)
    ranked = tuple(ranked_list)
    advisory_budget = 250 if max_bytes is None else max_bytes
    advisory = format_advisory(ranked, max_bytes=advisory_budget) if ranked else ""
    failing = bool(ranked)
    review_result: ReviewResult | None = None
    if review and ranked:
        def _snapshot_anchor(finding: Finding) -> str:
            text = files.get(finding.path)
            facts = cache.load(finding.path, text) if text is not None else None
            return enclosing_function(facts, finding.start_line)

        review_result = review_findings(
            findings=ranked,
            anchor_for=_snapshot_anchor,
            after_sources=files,
            diff_text="",
            changed_test_files=(),
            subject=f"cold snapshot audit of {root.name}",
            model=review_model,
            cache=cache,
        )
        advisory, failing = _apply_review_outcome(advisory, failing, review_result)

    wall_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    skipped = sorted(cache.skipped)
    payload: dict[str, Any] = {
        "mode": "audit-repo",
        "files_scanned": len(parsed_files),
        "skipped_unparsed_paths": skipped,
        "coverage": _snapshot_coverage(
            len(parsed_files),
            len(skipped),
            config_files_scanned=len(config_files),
            template_files_scanned=len(template_files),
        ),
        "runtime_edges_loaded": len(runtime_edges),
        "candidate_calls_inspected": candidate_calls_inspected,
        "advisory_text": advisory,
        "advisory_utf8_bytes": len(advisory.encode("utf-8")),
        "wall_ms": wall_ms,
        "min_confidence": min_confidence,
        "filtered_out_findings_count": filtered_out,
        "confidence_counts": confidence_tier_counts(ranked),
        "findings": [_finding_json(f) for f in ranked],
    }
    if review_result is not None:
        payload["review"] = review_result.to_dict()
    _emit_cli_output(output_format, payload, advisory, skipped)
    if fail_on_findings and failing:
        return 1
    return 0


def _load_solidity_sources(root: Path) -> dict[str, str]:
    if root.is_file():
        return {root.name: _decode_source(root.name, root.read_bytes())}
    skip_dirs = _SKIP_DIRS | {"lib", "out", "cache", "artifacts", "archive"}
    files: dict[str, str] = {}
    for p in sorted(root.rglob("*.sol")):
        rel = p.relative_to(root).as_posix()
        parts = rel.split("/")
        if any(part.startswith(".") or part in skip_dirs for part in parts[:-1]):
            continue
        if p.is_file():
            files[rel] = _decode_source(rel, p.read_bytes())
    return files


def _source_diagnostics(files: Mapping[str, str], mask: Callable[[str], str]) -> dict[str, str]:
    """Report structural delimiter failures detected by the lightweight scanner."""
    errors = {}
    closing = {")": "(", "]": "[", "}": "{"}
    for path, source in files.items():
        stack: list[str] = []
        for match in re.finditer(r"[()\[\]{}]", mask(source)):
            token = match[0]
            if token in "([{":
                stack.append(token)
            elif not stack or stack.pop() != closing[token]:
                errors[path] = f"unmatched {token} at line {source.count(chr(10), 0, match.start()) + 1}"
                break
        else:
            if stack:
                errors[path] = f"unclosed {stack[-1]}"
    return errors


def _parse_coverage(errors: Mapping[str, str]) -> dict[str, Any]:
    return {
        "parse_error_count": len(errors),
        "parse_errors": dict(errors),
        "parse_check": "masked_delimiter_balance",
    }


def _named_authorizations(manifest, files, language, findings):
    """Append a review finding for each explicitly requested role lacking proof."""
    if manifest is None:
        return {}
    from hashlib import sha256
    from .anchor import check_anchor_authorization
    from .anchor_policy import check_anchor_policy
    from .solc_authorization import check_compiled_authorization
    from .solidity import check_solidity_authorization

    check = check_anchor_authorization if language == "anchor" else check_solidity_authorization
    scope_key = "account" if language == "anchor" else "contract"
    try:
        requests = json.loads(manifest.read_text(encoding="utf-8"))
        if not isinstance(requests, list) or not requests:
            raise ValueError("expected a nonempty JSON array of obligations")
        results = []
        for req in requests:
            required = {"path", "symbol", "role", scope_key}
            if not isinstance(req, dict) or not required <= req.keys() or not all(isinstance(v, str) for v in req.values()):
                raise ValueError(f"each {language} obligation needs path, symbol, role, {scope_key}")
            path = req["path"]
            if not isinstance(path, str) or path not in files:
                raise ValueError(f"requested source absent from the audit: {path!r}")
            extra = req.keys() - required
            if not extra:
                evidence = check(source=files[path], **req)
            elif language == "anchor" and {"entry", "policy"} <= extra <= {"entry", "policy", "helper_path", "account_path"}:
                evidence = check_anchor_policy(
                    files,
                    path=path,
                    entry=req["entry"],
                    context=req["symbol"],
                    role=req["role"],
                    storage=req["account"],
                    policy=req["policy"],
                    helper_path=req.get("helper_path"),
                    account_path=req.get("account_path"),
                )
            elif language == "solidity" and extra == {"build_file", "build_sha256"}:
                artifact = (manifest.parent / req["build_file"]).read_bytes()
                if sha256(artifact).hexdigest() != req["build_sha256"]:
                    raise ValueError("compiler artifact digest mismatch")
                evidence = check_compiled_authorization(
                    json.loads(artifact),
                    files,
                    path=path,
                    contract=req["contract"],
                    symbol=req["symbol"],
                    role=req["role"],
                )
            else:
                raise ValueError(f"unsupported context keys for {language}: {sorted(extra)}")
            results.append(evidence.as_dict())
            if evidence.classification != "authorized":
                sites = evidence.call_path or evidence.relation_evidence or evidence.signer_evidence
                line = sites[0]["line"] if sites else 1
                detail = f"{req[scope_key]}.{req['role']} in {evidence.symbol}: {evidence.classification}"
                findings.append(
                    Finding(
                        "authorization_evidence_incomplete",
                        evidence.symbol,
                        sites[0].get("path", path) if sites else path,
                        line,
                        line,
                        "candidate",
                        (detail, evidence.reason) if evidence.reason else (detail,),
                    )
                )
        return {"authorization_checks": results}
    except ValueError as exc:
        raise AnalysisError(f"Named authorization audit: {exc}") from exc


def _run_audit_solidity(
    root: Path,
    max_bytes: int | None,
    output_format: str,
    fail_on_findings: bool,
    auth_obligations: Path | None = None,
    min_confidence: str = "candidate",
) -> int:
    t0 = time.perf_counter()
    sol_files = _load_solidity_sources(root)
    errors = _source_diagnostics(sol_files, strip_comments_and_strings)
    findings = audit_solidity_workspace({p: s for p, s in sol_files.items() if p not in errors})
    checks = _named_authorizations(auth_obligations, sol_files, "solidity", findings)
    ranked_list, filtered_out = filter_findings_by_confidence(rank_findings(findings), min_confidence)
    ranked = tuple(ranked_list)
    advisory_budget = 250 if max_bytes is None else max_bytes
    advisory = format_advisory(ranked, max_bytes=advisory_budget) if ranked else ""
    wall_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    files_scanned = len(sol_files) - len(errors)
    payload: dict[str, Any] = {
        "mode": "audit-solidity",
        **checks,
        "files_scanned": files_scanned,
        "coverage": _snapshot_coverage(files_scanned, len(errors)),
        **_parse_coverage(errors),
        "advisory_text": advisory,
        "advisory_utf8_bytes": len(advisory.encode("utf-8")),
        "wall_ms": wall_ms,
        "min_confidence": min_confidence,
        "filtered_out_findings_count": filtered_out,
        "confidence_counts": confidence_tier_counts(ranked),
        "findings": [_finding_json(f) for f in ranked],
    }
    _emit_cli_output(output_format, payload, advisory, [])
    if fail_on_findings and ranked:
        return 1
    return 0


def _run_fork_diff(
    upstream_path: Path,
    fork_path: Path,
    max_bytes: int | None,
    output_format: str,
    fail_on_findings: bool,
    min_confidence: str = "candidate",
) -> int:
    t0 = time.perf_counter()
    upstream_files = _load_solidity_sources(upstream_path)
    fork_files = _load_solidity_sources(fork_path)
    upstream_errors = _source_diagnostics(upstream_files, strip_comments_and_strings)
    fork_errors = _source_diagnostics(fork_files, strip_comments_and_strings)
    include_non_prod = upstream_path.is_file() and fork_path.is_file()
    findings, summary = analyze_solidity_fork_diff(
        {p: s for p, s in upstream_files.items() if p not in upstream_errors},
        {p: s for p, s in fork_files.items() if p not in fork_errors},
        include_non_prod=include_non_prod,
    )
    ranked_list, filtered_out = filter_findings_by_confidence(rank_findings(findings), min_confidence)
    ranked = tuple(ranked_list)
    advisory_budget = 250 if max_bytes is None else max_bytes
    advisory = format_advisory(ranked, max_bytes=advisory_budget) if ranked else ""
    wall_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    payload: dict[str, Any] = {
        "mode": "solidity-fork-diff",
        "upstream_path": str(upstream_path),
        "fork_path": str(fork_path),
        "advisory_text": advisory,
        "advisory_utf8_bytes": len(advisory.encode("utf-8")),
        "wall_ms": wall_ms,
        "min_confidence": min_confidence,
        "filtered_out_findings_count": filtered_out,
        "confidence_counts": confidence_tier_counts(ranked),
        "findings": [_finding_json(f) for f in ranked],
        **summary,
        **_parse_coverage(
            {
                **{f"upstream/{p}": e for p, e in upstream_errors.items()},
                **{f"fork/{p}": e for p, e in fork_errors.items()},
            }
        ),
    }
    _emit_cli_output(output_format, payload, advisory, [])
    if fail_on_findings and ranked:
        return 1
    return 0


def _run_qualify_foundry(
    *,
    trace_path: Path,
    out_dir: Path,
    finding_json_path: Path,
    review_json_path: Path,
    source_pin: str,
    suite: str | None,
    predeployed_json_path: Path | None,
    runner_id: str | None,
    reproduced: bool,
    require_strict_edge: bool,
    output_format: str,
) -> int:
    import hashlib
    from .foundry_receipts import discover_forge_artifacts, qualify_with_foundry_trace
    from .qualification import AdmittedRunnerAttestation

    raw_trace_bytes = trace_path.read_bytes()
    bindings = discover_forge_artifacts(out_dir)
    f_raw = json.loads(finding_json_path.read_text(encoding="utf-8"))
    if not isinstance(f_raw, dict):
        raise AnalysisError("--finding-json must contain a JSON object.")
    finding = Finding(
        detector=str(f_raw["detector"]),
        symbol=str(f_raw["symbol"]),
        path=str(f_raw["path"]),
        start_line=int(f_raw.get("start_line", 1)),
        end_line=int(f_raw.get("end_line", f_raw.get("start_line", 1))),
        confidence=str(f_raw.get("confidence", "candidate")),
        evidence=tuple(str(e) for e in (f_raw.get("evidence") or ())),
        resolution_source=str(f_raw.get("resolution_source", "static_ast")),
        value_surfaces=tuple(str(v) for v in (f_raw.get("value_surfaces") or ())),
    )
    review_raw = json.loads(review_json_path.read_text(encoding="utf-8"))
    if not isinstance(review_raw, dict):
        raise AnalysisError("--review-json must contain a JSON object.")
    predeployed: dict[str, str] | None = None
    if predeployed_json_path is not None:
        pre_raw = json.loads(predeployed_json_path.read_text(encoding="utf-8"))
        if not isinstance(pre_raw, dict):
            raise AnalysisError("--predeployed-json must contain a JSON object mapping address -> contract.")
        predeployed = {str(k): str(v) for k, v in pre_raw.items()}

    attestation = None
    if runner_id:
        attestation = AdmittedRunnerAttestation(
            runner_id=runner_id,
            source_pin=source_pin,
            trace_sha256=hashlib.sha256(raw_trace_bytes).hexdigest(),
            reproduced=reproduced,
        )

    try:
        qual = qualify_with_foundry_trace(
            finding,
            review_raw,
            raw_trace_bytes,
            bindings,
            source_pin=source_pin,
            suite=suite,
            admitted_runner=attestation,
            require_strict_edge=require_strict_edge,
            predeployed_addresses=predeployed,
        )
    except (ValueError, KeyError, json.JSONDecodeError) as exc:
        raise AnalysisError(f"Foundry qualification failed: {exc}") from exc

    ev = qual.execution_evidence
    payload: dict[str, Any] = {
        "mode": "qualify-foundry",
        "state": qual.state.value,
        "ready_for_execution": qual.ready_for_execution,
        "holds": list(qual.holds),
        "authority": qual.authority,
        "receipt_digest": qual.receipt_digest,
        "execution_evidence": {
            "source_pin": ev.source_pin,
            "receipt_digest": ev.receipt_digest,
            "target_symbol": ev.target_symbol,
            "matched_edges": [list(e) for e in ev.matched_edges],
            "attributed_targets": [list(a) for a in ev.attributed_targets],
            "reverted_targets": list(ev.reverted_targets),
            "target_observed": ev.target_observed,
            "caller_edge_observed": ev.caller_edge_observed,
            "unresolved_reason_counts": dict(ev.unresolved_reason_counts),
        }
        if ev is not None
        else None,
    }
    advisory = (
        f"qualify-foundry: state={qual.state.value} ready={qual.ready_for_execution} "
        f"holds={','.join(qual.holds) or 'none'}"
    )
    _emit_cli_output(output_format, payload, advisory, [])
    return 0


def _load_rust_sources(root: Path) -> dict[str, str]:
    if root.is_file():
        return {root.name: _decode_source(root.name, root.read_bytes())}
    skip_dirs = _SKIP_DIRS | {"target", "vendor", "third_party"}
    files: dict[str, str] = {}
    for p in sorted(root.rglob("*.rs")):
        rel = p.relative_to(root).as_posix()
        parts = rel.split("/")
        if any(part.startswith(".") or part in skip_dirs for part in parts[:-1]):
            continue
        if p.is_file():
            files[rel] = _decode_source(rel, p.read_bytes())
    return files


def _load_client_sources(root: Path) -> dict[str, str]:
    exts = (".ts", ".tsx", ".js", ".mjs", ".cjs", ".rs")
    if root.is_file():
        return {root.name: _decode_source(root.name, root.read_bytes())}
    skip_dirs = _SKIP_DIRS | {"target", "vendor", "third_party", "dist", "build", "node_modules"}
    files: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file() or not p.name.lower().endswith(exts):
            continue
        rel = p.relative_to(root).as_posix()
        parts = rel.split("/")
        if any(part.startswith(".") or part in skip_dirs for part in parts[:-1]):
            continue
        try:
            files[rel] = _decode_source(rel, p.read_bytes())
        except AnalysisError:
            continue
    return files


def _run_check_openapi(
    spec_path: Path,
    root: Path,
    max_bytes: int | None,
    output_format: str,
    fail_on_findings: bool,
    min_confidence: str = "candidate",
) -> int:
    from .api_contract import Unsupported, compare_openapi_to_python_sources, load_openapi_document

    t0 = time.perf_counter()
    if not spec_path.is_file():
        raise AnalysisError(f"OpenAPI spec does not exist: {spec_path}")
    if not root.exists():
        raise AnalysisError(f"Python root does not exist: {root}")
    try:
        document = load_openapi_document(spec_path)
    except (Unsupported, json.JSONDecodeError, OSError) as exc:
        raise AnalysisError(f"Failed to load OpenAPI spec: {exc}") from exc
    py_files = _load_python_tree(root) if root.is_dir() else {root.name: _decode_source(root.name, root.read_bytes())}
    result = compare_openapi_to_python_sources(document, py_files)
    raw_findings = [
        Finding(
            detector=str(f["detector"]),
            symbol=str(f["symbol"]),
            path=str(f["path"]),
            start_line=int(f["start_line"]),
            end_line=int(f["end_line"]),
            confidence=str(f["confidence"]),
            evidence=tuple(str(e) for e in (f.get("evidence") or ())),
            resolution_source=str(f.get("resolution_source", "openapi_static_ast")),
        )
        for f in result["findings"]
    ]
    ranked_list, filtered_out = filter_findings_by_confidence(rank_findings(raw_findings), min_confidence)
    ranked = tuple(ranked_list)
    advisory_budget = 250 if max_bytes is None else max_bytes
    advisory = format_advisory(ranked, max_bytes=advisory_budget) if ranked else ""
    wall_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    payload: dict[str, Any] = {
        "mode": "check-openapi",
        "spec_path": str(spec_path),
        "python_files_scanned": len(py_files),
        "contract_operation_count": len(result["contract_operations"]),
        "static_routes": result["static_routes"],
        "aligned_count": len(result["aligned_operations"]),
        "unmatched_contract_operations": result["unmatched_contract_operations"],
        "opaque_prefixes": result["opaque_prefixes"],
        "unscored": result["unscored"],
        "advisory_text": advisory,
        "advisory_utf8_bytes": len(advisory.encode("utf-8")),
        "wall_ms": wall_ms,
        "min_confidence": min_confidence,
        "filtered_out_findings_count": filtered_out,
        "confidence_counts": confidence_tier_counts(ranked),
        "findings": [_finding_json(f) for f in ranked],
    }
    _emit_cli_output(output_format, payload, advisory, [])
    if fail_on_findings and ranked:
        return 1
    return 0


def _run_check_anchor_idl(
    idl_path: Path,
    root: Path,
    max_bytes: int | None,
    output_format: str,
    fail_on_findings: bool,
    min_confidence: str = "candidate",
) -> int:
    from .anchor_arguments import audit_anchor_idl_workspace

    t0 = time.perf_counter()
    if not idl_path.is_file():
        raise AnalysisError(f"Anchor IDL does not exist: {idl_path}")
    if not root.exists():
        raise AnalysisError(f"Client root does not exist: {root}")
    try:
        idl_doc = json.loads(idl_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise AnalysisError(f"Failed to load Anchor IDL: {exc}") from exc
    client_files = _load_client_sources(root)
    result = audit_anchor_idl_workspace(idl_doc, client_files)
    ranked_list, filtered_out = filter_findings_by_confidence(rank_findings(result["findings"]), min_confidence)
    ranked = tuple(ranked_list)
    advisory_budget = 250 if max_bytes is None else max_bytes
    advisory = format_advisory(ranked, max_bytes=advisory_budget) if ranked else ""
    wall_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    payload: dict[str, Any] = {
        "mode": "check-anchor-idl",
        "idl_path": str(idl_path),
        "producer_rev": result["producer_rev"],
        "client_files_scanned": len(client_files),
        "instructions_checked": result["instructions_checked"],
        "sites_checked": result["sites_checked"],
        "matches": result["matches"],
        "drift": result["drift"],
        "unknown": result["unknown"],
        "advisory_text": advisory,
        "advisory_utf8_bytes": len(advisory.encode("utf-8")),
        "wall_ms": wall_ms,
        "min_confidence": min_confidence,
        "filtered_out_findings_count": filtered_out,
        "confidence_counts": confidence_tier_counts(ranked),
        "findings": [_finding_json(f) for f in ranked],
    }
    _emit_cli_output(output_format, payload, advisory, [])
    if fail_on_findings and ranked:
        return 1
    return 0


def _run_audit_anchor(
    root: Path,
    max_bytes: int | None,
    output_format: str,
    fail_on_findings: bool,
    auth_obligations: Path | None = None,
    min_confidence: str = "candidate",
) -> int:
    t0 = time.perf_counter()
    rs_files = _load_rust_sources(root)
    errors = _source_diagnostics(rs_files, strip_rust_comments_and_strings)
    findings = audit_anchor_workspace({p: s for p, s in rs_files.items() if p not in errors})
    checks = _named_authorizations(auth_obligations, rs_files, "anchor", findings)
    ranked_list, filtered_out = filter_findings_by_confidence(rank_findings(findings), min_confidence)
    ranked = tuple(ranked_list)
    advisory_budget = 250 if max_bytes is None else max_bytes
    advisory = format_advisory(ranked, max_bytes=advisory_budget) if ranked else ""
    wall_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    payload: dict[str, Any] = {
        "mode": "audit-anchor",
        **checks,
        "files_scanned": len(rs_files) - len(errors),
        **_parse_coverage(errors),
        "advisory_text": advisory,
        "advisory_utf8_bytes": len(advisory.encode("utf-8")),
        "wall_ms": wall_ms,
        "min_confidence": min_confidence,
        "filtered_out_findings_count": filtered_out,
        "confidence_counts": confidence_tier_counts(ranked),
        "findings": [_finding_json(f) for f in ranked],
    }
    _emit_cli_output(output_format, payload, advisory, [])
    if fail_on_findings and ranked:
        return 1
    return 0


def _run_audit_rust(
    root: Path,
    max_bytes: int | None,
    output_format: str,
    fail_on_findings: bool,
    min_confidence: str = "candidate",
) -> int:
    t0 = time.perf_counter()
    rs_files = _load_rust_sources(root)
    try:
        findings, errors = audit_rust_workspace_with_diagnostics(rs_files)
    except RustAstUnavailableError as exc:
        if output_format == "json":
            print(json.dumps({"mode": "audit-rust", "error": str(exc)}, indent=2))
        else:
            print(str(exc), file=sys.stderr)
        return 2
    ranked_list, filtered_out = filter_findings_by_confidence(rank_findings(findings), min_confidence)
    ranked = tuple(ranked_list)
    advisory_budget = 250 if max_bytes is None else max_bytes
    advisory = format_advisory(ranked, max_bytes=advisory_budget) if ranked else ""
    wall_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    payload: dict[str, Any] = {
        "mode": "audit-rust",
        "files_scanned": len(rs_files) - len(errors),
        "parse_error_count": len(errors),
        "parse_errors": dict(errors),
        "parse_check": "tree_sitter_rust",
        "advisory_text": advisory,
        "advisory_utf8_bytes": len(advisory.encode("utf-8")),
        "wall_ms": wall_ms,
        "min_confidence": min_confidence,
        "filtered_out_findings_count": filtered_out,
        "confidence_counts": confidence_tier_counts(ranked),
        "findings": [_finding_json(f) for f in ranked],
    }
    _emit_cli_output(output_format, payload, advisory, [])
    if fail_on_findings and ranked:
        return 1
    return 0


def _run_pair_delta(
    before_path: Path,
    after_path: Path,
    max_bytes: int | None,
    output_format: str,
    fail_on_findings: bool,
    enable: Iterable[str] = (),
    min_confidence: str = "candidate",
) -> int:
    if before_path.is_dir() != after_path.is_dir():
        raise AnalysisError("--before and --after must either both be files or both be directories.")
    if before_path.is_dir() and after_path.is_dir():
        return _run_fork_diff(
            upstream_path=before_path,
            fork_path=after_path,
            max_bytes=max_bytes,
            output_format=output_format,
            fail_on_findings=fail_on_findings,
            min_confidence=min_confidence,
        )
    t0 = time.perf_counter()
    rel = after_path.name
    before_text = _decode_source(before_path.name, before_path.read_bytes())
    after_text = _decode_source(after_path.name, after_path.read_bytes())
    advisory_budget = 250 if max_bytes is None else max_bytes
    delta_meta: dict[str, Any] = {}
    if before_path.suffix.lower() == ".sol" or after_path.suffix.lower() == ".sol":
        mode = "solidity-delta"
        findings, delta_meta = analyze_solidity_delta({rel: before_text}, {rel: after_text})
    else:
        mode = "python-delta"
        _check_source_syntax(before_path.name, before_text)
        _check_source_syntax(after_path.name, after_text)
        pair_cache = FactCache()
        findings = analyze_delta({rel: before_text}, {rel: after_text}, cache=pair_cache, enable=enable)
        delta_meta["actual_delta"] = summarize_actual_delta(
            {rel: pair_cache.load(rel, before_text)},
            {rel: pair_cache.load(rel, after_text)},
            findings=findings,
        )
    ranked_list, filtered_out = filter_findings_by_confidence(rank_findings(findings), min_confidence)
    ranked = tuple(ranked_list)
    advisory = format_advisory(ranked, max_bytes=advisory_budget) if ranked else ""
    wall_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    payload: dict[str, Any] = {
        "mode": mode,
        "before_path": before_path.name,
        "after_path": after_path.name,
        "advisory_text": advisory,
        "advisory_utf8_bytes": len(advisory.encode("utf-8")),
        "wall_ms": wall_ms,
        "min_confidence": min_confidence,
        "filtered_out_findings_count": filtered_out,
        "confidence_counts": confidence_tier_counts(ranked),
        "findings": [_finding_json(f) for f in ranked],
        **delta_meta,
    }
    _emit_cli_output(output_format, payload, advisory, [])
    if fail_on_findings and ranked:
        return 1
    return 0


def _commit_exists(top: Path, commit: str) -> bool:
    try:
        _git(top, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{commit}^{{commit}}")
    except AnalysisError:
        return False
    return True


def _run_hook(kind: str, raw_event: str, enable: Iterable[str] = ()) -> int:
    """Adapt an agent lifecycle hook event. A hook never fails the agent's tool call or turn.

    agent-post-edit adds newly opened obligations as context after an Edit or Write.
    agent-stop blocks completion once while obligations it has not yet listed are open.
    State is kept per session in .mipdelta/ at the top of the repository, with the
    baseline pinned to the commit that was current when the session's first obligation opened.
    """
    try:
        event = json.loads(raw_event) if raw_event.strip() else {}
    except json.JSONDecodeError:
        return 0
    if not isinstance(event, dict):
        return 0
    if kind == "agent-stop" and event.get("stop_hook_active"):
        return 0
    edited = ""
    if kind == "agent-post-edit":
        tool_input = event.get("tool_input")
        edited = str(tool_input.get("file_path") or "") if isinstance(tool_input, dict) else ""
        if edited and not edited.endswith((".py", ".pyi")):
            return 0
    try:
        t0 = time.perf_counter()
        root = Path(
            os.environ.get("MIPDELTA_PROJECT_DIR")
            or os.environ.get("AGENT_PROJECT_DIR")
            or event.get("cwd")
            or "."
        ).resolve()
        top, head = _git_baseline(root, "HEAD")
        session = re.sub(r"[^A-Za-z0-9_-]", "_", str(event.get("session_id") or "default"))[:80]
        ledger_path = top / ".mipdelta" / f"ledger-{session}.json"
        ledger, pinned = _load_ledger_file(ledger_path)
        commit = pinned if pinned and _commit_exists(top, pinned) else head
        before = ledger.to_dict()
        rel_edited = _relative_edit(edited, root, top) if kind == "agent-post-edit" else None
        check = _collect_git_findings(
            root, (top, commit), root / ".mipdelta" / "runtime", local_first=True, enable=enable
        )
        update = ledger.update(check.findings, check.anchor_for, edited_path=rel_edited)
        actual_delta = summarize_actual_delta(
            check.before_changed_facts,
            check.after_changed_facts,
            opened=update.opened,
            discharged=update.discharged,
            open_obligations=update.open,
        )
        output: dict[str, Any] | None = None
        pending: tuple[Obligation, ...] = ()
        if kind == "agent-post-edit":
            if update.thrashing:
                text = format_thrash_advisory(update, edited_path=rel_edited, max_bytes=600, show_ids=True)
                output = {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}
            elif update.opened:
                text = format_advisory(rank_findings(item.finding for item in update.opened), max_bytes=250)
                output = {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}
        else:
            pending = ledger.unreported_at_stop()
            if pending:
                ledger.mark_reported_at_stop(pending)
                listed = format_open_obligations(update.open, max_bytes=600, show_ids=True)
                relative = ledger_path.relative_to(top).as_posix()
                output = {
                    "decision": "block",
                    "reason": (
                        f"{listed} Review these sites before finishing. If one is intentional, say so, "
                        f"or record it with: mip-delta --waive ID --ledger {relative}"
                    ),
                    "actual_delta": actual_delta,
                }
        if ledger.to_dict() != before:
            _save_ledger_file(ledger_path, ledger, commit)
        if output is not None:
            print(json.dumps(output))
        wall_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        # A quiet invocation in a session with no ledger leaves no state behind,
        # unless MIPDELTA_LOG_ALL_RUNS asks for every run to be recorded.
        if ledger_path.exists() or os.environ.get("MIPDELTA_LOG_ALL_RUNS"):
            try:
                _prepare_state_dir(ledger_path.parent)
                extra = {"edited_path": rel_edited} if kind == "agent-post-edit" else {}
                raw_session = event.get("session_id")
                log = _EventLog(
                    ledger_path, session=None if raw_session is None else str(raw_session), base_commit=commit, **extra
                )
                log.obligations("opened", update.opened)
                log.obligations("discharged", update.discharged)
                if update.thrashing:
                    log.add(
                        "thrashing",
                        reopened_ids=[item.id for item in update.reopened],
                        stalled_writes=update.stalled_writes,
                        open_count=len(update.open),
                    )
                if pending:
                    log.add("stop_blocked", ids=[item.id for item in update.open], new_ids=[item.id for item in pending])
                log.run(kind, wall_ms, update, len(check.changed_paths), check.workspace_parsed)
                log.flush()
            except Exception as exc:  # noqa: BLE001 - a hook never fails the tool call or the turn
                _log_failure(exc)
    except (AnalysisError, OSError) as exc:
        # An edit in progress may not parse, and the directory may not be a repository.
        if os.environ.get("MIPDELTA_HOOK_DEBUG"):
            print(f"mip-delta hook: {exc}", file=sys.stderr)
    return 0


def _run_monitored_pytest(
    root: Path,
    pytest_args: str,
    base_ref: str,
    baseline: tuple[Path, str],
    runtime_dir: Path,
    max_bytes: int | None,
    output_format: str,
    fail_on_findings: bool,
    ledger_path: Path | None = None,
    show_open: bool = False,
    enable: Iterable[str] = (),
    review: bool = False,
    review_model: str | None = None,
    min_confidence: str = "candidate",
) -> int:
    shard_dir = runtime_dir.resolve()
    shard_dir.mkdir(parents=True, exist_ok=True)
    bootstrap_dir = shard_dir / "_bootstrap"
    bootstrap_dir.mkdir(parents=True, exist_ok=True)
    (bootstrap_dir / "sitecustomize.py").write_text(
        "import os\n"
        "if os.environ.get('MIPDELTA_MONITOR_CONFIG'):\n"
        "    from mipdelta.monitoring import install_process_collector_from_env\n"
        "    install_process_collector_from_env()\n",
        encoding="utf-8",
    )
    src_root = Path(__file__).resolve().parents[1]
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["MIPDELTA_MONITOR_CONFIG"] = json.dumps(
        {
            "include_roots": [str(baseline[0])],
            "max_events_per_site": 1,
            "shard_dir": str(shard_dir),
        }
    )
    candidates: list[str] = [str(bootstrap_dir)]
    for candidate_root in (baseline[0], root):
        src_dir = candidate_root / "src"
        if src_dir.is_dir():
            candidates.append(str(src_dir))
        candidates.append(str(candidate_root))
    if env.get("PYTHONPATH"):
        candidates.extend(p for p in env["PYTHONPATH"].split(os.pathsep) if p)
    candidates.append(str(src_root))

    deduped: list[str] = []
    seen_paths: set[str] = set()
    for p in candidates:
        norm = os.path.normcase(os.path.abspath(p))
        if norm not in seen_paths:
            seen_paths.add(norm)
            deduped.append(p)
    env["PYTHONPATH"] = os.pathsep.join(deduped)

    extra_args = shlex.split(pytest_args) if pytest_args else []
    cmd = [sys.executable, "-m", "pytest", *extra_args]
    proc = subprocess.run(cmd, cwd=str(root), env=env, check=False)

    try:
        check_rc = _run_git_check(
            root=root,
            base_ref=base_ref,
            baseline=baseline,
            runtime_dir=shard_dir,
            max_bytes=max_bytes,
            output_format=output_format,
            fail_on_findings=fail_on_findings,
            ledger_path=ledger_path,
            show_open=show_open,
            enable=enable,
            source="run-pytest",
            review=review,
            review_model=review_model,
            min_confidence=min_confidence,
        )
    except (AnalysisError, ReviewError, OSError) as exc:
        check_rc = _report_error(exc, output_format == "json")
    return proc.returncode if proc.returncode != 0 else check_rc


def main_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mip-delta",
        description="MipCode v0.6 research preview for Python & Solidity contract changes.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--root", type=Path, default=Path("."), help="Workspace root directory")
    parser.add_argument("--write-path", type=str, default=None, help="Relative path of the modified Python file")
    parser.add_argument("--candidate-file", type=Path, default=None, help="Path to file containing proposed new UTF-8 source")
    parser.add_argument(
        "--check-git",
        action="store_true",
        help="Compare git working tree against --base-ref (default HEAD) + any runtime edges in --runtime-dir",
    )
    parser.add_argument(
        "--check-merge",
        action="store_true",
        help="Analyze an in-progress git merge (MERGE_HEAD) or latest merge commit (HEAD^1..HEAD^2) against its merge-base",
    )
    parser.add_argument(
        "--audit-repo",
        action="store_true",
        help="Scan current workspace snapshot for standing wrapper parameter drops, dead self.<param> stores, and override incompatibilities without a git diff",
    )
    parser.add_argument(
        "--audit-solidity",
        action="store_true",
        help="Scan Solidity (.sol) files under --root (directory or single file) for structural contract defects",
    )
    parser.add_argument(
        "--fork-diff",
        action="store_true",
        help="Compare fork Solidity tree (--root) against upstream Solidity tree (--upstream) for invariant regressions",
    )
    parser.add_argument(
        "--upstream",
        type=Path,
        default=None,
        help="Upstream Solidity directory or .sol file for --fork-diff comparison",
    )
    parser.add_argument(
        "--audit-anchor",
        action="store_true",
        help="Scan Anchor/Solana (.rs) files under --root (directory or single file) for sibling account constraint asymmetry",
    )
    parser.add_argument(
        "--audit-rust",
        action="store_true",
        help="Scan Rust (.rs) files under --root using optional tree-sitter AST checks (e.g. trait-delegation omissions)",
    )
    parser.add_argument("--before", type=Path, default=None, help="Before-change source file or directory for pair delta comparison (.sol or .py)")
    parser.add_argument("--after", type=Path, default=None, help="After-change source file or directory for pair delta comparison (.sol or .py)")
    parser.add_argument(
        "--run-pytest",
        action="store_true",
        help="Opt-in dynamic supplement: run pytest under Python 3.12 sys.monitoring and evaluate post-test deltas against --base-ref",
    )
    parser.add_argument("--pytest-args", type=str, default="", help="Arguments forwarded to pytest when --run-pytest is used")
    parser.add_argument(
        "--base-ref",
        type=str,
        default=None,
        help="Git ref to compare working tree against (default: HEAD for --check-git; auto-resolved merge-base for --check-merge)",
    )
    parser.add_argument(
        "--runtime-dir",
        type=Path,
        default=None,
        help="Directory containing sys.monitoring edges-*.json shards (default: <root>/.mipdelta/runtime)",
    )
    parser.add_argument(
        "--fail-on-findings",
        action="store_true",
        help="Exit with status 1 if any contract delta findings are emitted (for strict pre-commit hooks)",
    )
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=None,
        help="Maximum UTF-8 bytes of advisory text (default: 250, or 600 for the --open list)",
    )
    parser.add_argument(
        "--ledger",
        type=Path,
        default=None,
        help="JSON file that keeps open obligations between checks; text output then names only new ones",
    )
    parser.add_argument("--open", action="store_true", help="With --ledger, list every obligation still open")
    parser.add_argument("--waive", metavar="ID", default=None, help="Mark an open obligation in --ledger as intentional")
    parser.add_argument("--reason", default="", help="Note stored with --waive")
    parser.add_argument(
        "--hook",
        choices=("agent-post-edit", "agent-stop"),
        default=None,
        help="Read an agent lifecycle hook JSON event on stdin and answer in hook JSON format",
    )
    parser.add_argument(
        "--enable",
        action="append",
        choices=sorted(OPT_IN_DETECTORS),
        default=[],
        metavar="DETECTOR",
        help="Also run an opt-in detector (repeatable): " + ", ".join(sorted(OPT_IN_DETECTORS)),
    )
    parser.add_argument(
        "--review",
        action="store_true",
        help="Run Stage-2 LLM micro-triage (GEMINI_API_KEY/GOOGLE_API_KEY or OPENAI_API_KEY) only when Stage 1 emits findings",
    )
    parser.add_argument(
        "--min-confidence",
        choices=("candidate", "high"),
        default="candidate",
        help="Minimum confidence tier to emit (Two-Tier Audit Mode: 'candidate' default or 'high')",
    )
    parser.add_argument(
        "--review-model",
        type=str,
        default=None,
        help="Model override for --review (default: gemini-2.5-flash for Gemini, gpt-4.1-mini for OpenAI/Codex)",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json", "github"),
        default=None,
        help="Output format: text (default), json, or github (GitHub Actions ::warning annotations)",
    )
    parser.add_argument("--json", action="store_true", help="Emit full JSON readout (shorthand for --format json)")
    parser.add_argument(
        "--auth-obligations",
        type=Path,
        metavar="JSON",
        help="Check named signer/role obligations during an Anchor or Solidity audit",
    )
    parser.add_argument(
        "--check-openapi",
        type=Path,
        default=None,
        metavar="SPEC",
        help="Zero-boot static comparison of a committed OpenAPI JSON/YAML spec against Python routes under --root",
    )
    parser.add_argument(
        "--check-anchor-idl",
        type=Path,
        default=None,
        metavar="IDL",
        help="Zero-boot static comparison of a committed Anchor idl.json against TS/JS/Rust clients under --root",
    )
    parser.add_argument(
        "--qualify-foundry",
        action="store_true",
        help="Attach and verify a Forge -vvvv --json trace receipt against a finding and review JSON",
    )
    parser.add_argument("--trace", type=Path, default=None, help="Path to forge test -vvvv --json trace file")
    parser.add_argument("--out-dir", type=Path, default=None, help="Path to Forge out/ artifact directory")
    parser.add_argument("--finding-json", type=Path, default=None, help="Path to Finding JSON object for --qualify-foundry")
    parser.add_argument("--review-json", type=Path, default=None, help="Path to Stage-2 review JSON object for --qualify-foundry")
    parser.add_argument("--source-pin", type=str, default=None, help="Exact source revision/commit pin for --qualify-foundry")
    parser.add_argument("--suite", type=str, default=None, help="Optional Forge test suite key selector for --qualify-foundry")
    parser.add_argument("--predeployed-json", type=Path, default=None, help="Optional JSON mapping predeployed address -> contract name")
    parser.add_argument("--runner-id", type=str, default=None, help="Optional admitted runner ID for --qualify-foundry attestation")
    parser.add_argument("--reproduced", action="store_true", help="Mark --runner-id attestation as reproduced=True")
    parser.add_argument("--require-strict-edge", action="store_true", help="Require direct caller->callee edge for --qualify-foundry")
    args = parser.parse_args(argv)
    if args.auth_obligations and (args.audit_anchor == args.audit_solidity):
        parser.error("--auth-obligations requires one of --audit-anchor or --audit-solidity")
    if args.qualify_foundry:
        missing = [
            flag
            for flag, val in (
                ("--trace", args.trace),
                ("--out-dir", args.out_dir),
                ("--finding-json", args.finding_json),
                ("--review-json", args.review_json),
                ("--source-pin", args.source_pin),
            )
            if not val
        ]
        if missing:
            parser.error(f"--qualify-foundry requires: {', '.join(missing)}")

    if args.json and args.format is not None and args.format != "json":
        parser.error("--json conflicts with --format.")
    output_format = "json" if args.json else (args.format or "text")
    as_json = output_format == "json"

    if args.hook:
        return _run_hook(args.hook, sys.stdin.buffer.read().decode("utf-8", errors="replace"), args.enable)
    if args.waive is not None:
        if args.ledger is None:
            parser.error("--waive needs --ledger.")
        try:
            ledger, base_commit = _load_ledger_file(args.ledger)
            if not ledger.waive(args.waive, args.reason):
                raise AnalysisError(f"No open obligation {args.waive} in {args.ledger}")
            _save_ledger_file(args.ledger, ledger, base_commit)
        except (AnalysisError, OSError) as exc:
            return _report_error(exc, as_json)
        try:
            log = _EventLog(args.ledger, session=_ledger_session(args.ledger.resolve()), base_commit=base_commit)
            log.add("waived", id=args.waive, reason=args.reason or "waived")
            log.flush()
        except Exception as exc:  # noqa: BLE001 - logging must never change the exit status
            _log_failure(exc)
        return 0
    if args.open and args.ledger is None:
        parser.error("--open needs --ledger.")
    if (args.before is None) != (args.after is None):
        parser.error("--before and --after must be passed together.")
    if args.fork_diff and args.upstream is None:
        parser.error("--fork-diff requires --upstream.")
    if args.upstream is not None and not args.fork_diff:
        parser.error("--upstream requires --fork-diff.")
    if args.ledger is not None and not (args.check_git or args.check_merge or args.run_pytest):
        parser.error("--ledger applies to --check-git, --check-merge, and --run-pytest.")
    if not (
        args.check_git
        or args.check_merge
        or args.run_pytest
        or args.audit_repo
        or args.audit_solidity
        or args.fork_diff
        or args.audit_anchor
        or args.audit_rust
        or args.check_openapi is not None
        or args.check_anchor_idl is not None
        or args.qualify_foundry
        or (args.before is not None and args.after is not None)
        or (args.write_path and args.candidate_file is not None)
    ):
        parser.error(
            "Either pass --check-git, --check-merge, --run-pytest, --audit-repo, --audit-solidity, "
            "--fork-diff, --audit-anchor, --audit-rust, --before/--after, or both --write-path and --candidate-file."
        )

    try:
        if args.qualify_foundry:
            return _run_qualify_foundry(
                trace_path=args.trace.resolve(),
                out_dir=args.out_dir.resolve(),
                finding_json_path=args.finding_json.resolve(),
                review_json_path=args.review_json.resolve(),
                source_pin=str(args.source_pin),
                suite=args.suite,
                predeployed_json_path=args.predeployed_json.resolve() if args.predeployed_json else None,
                runner_id=args.runner_id,
                reproduced=bool(args.reproduced),
                require_strict_edge=bool(args.require_strict_edge),
                output_format=output_format,
            )

        if args.before is not None and args.after is not None:
            return _run_pair_delta(
                before_path=args.before.resolve(),
                after_path=args.after.resolve(),
                max_bytes=args.max_bytes,
                output_format=output_format,
                fail_on_findings=args.fail_on_findings,
                enable=args.enable,
                min_confidence=args.min_confidence,
            )

        root = args.root.resolve()
        if args.fork_diff:
            upstream_resolved = args.upstream.resolve()
            if not upstream_resolved.exists():
                raise AnalysisError(f"Upstream Solidity target does not exist: {upstream_resolved}")
            if not root.exists():
                raise AnalysisError(f"Fork Solidity target does not exist: {root}")
            return _run_fork_diff(
                upstream_path=upstream_resolved,
                fork_path=root,
                max_bytes=args.max_bytes,
                output_format=output_format,
                fail_on_findings=args.fail_on_findings,
                min_confidence=args.min_confidence,
            )
        if args.audit_solidity:
            if not root.exists():
                raise AnalysisError(f"Solidity audit target does not exist: {root}")
            return _run_audit_solidity(
                root=root,
                auth_obligations=args.auth_obligations,
                max_bytes=args.max_bytes,
                output_format=output_format,
                fail_on_findings=args.fail_on_findings,
                min_confidence=args.min_confidence,
            )
        if args.check_openapi is not None:
            return _run_check_openapi(
                spec_path=args.check_openapi.resolve(),
                root=root,
                max_bytes=args.max_bytes,
                output_format=output_format,
                fail_on_findings=args.fail_on_findings,
                min_confidence=args.min_confidence,
            )
        if args.check_anchor_idl is not None:
            return _run_check_anchor_idl(
                idl_path=args.check_anchor_idl.resolve(),
                root=root,
                max_bytes=args.max_bytes,
                output_format=output_format,
                fail_on_findings=args.fail_on_findings,
                min_confidence=args.min_confidence,
            )
        if args.audit_anchor:
            if not root.exists():
                raise AnalysisError(f"Anchor audit target does not exist: {root}")
            return _run_audit_anchor(
                root=root,
                auth_obligations=args.auth_obligations,
                max_bytes=args.max_bytes,
                output_format=output_format,
                fail_on_findings=args.fail_on_findings,
                min_confidence=args.min_confidence,
            )
        if args.audit_rust:
            if not root.exists():
                raise AnalysisError(f"Rust audit target does not exist: {root}")
            return _run_audit_rust(
                root=root,
                max_bytes=args.max_bytes,
                output_format=output_format,
                fail_on_findings=args.fail_on_findings,
                min_confidence=args.min_confidence,
            )
        if not root.is_dir():
            raise AnalysisError(f"Workspace root is not a directory: {root}")
        runtime_dir = args.runtime_dir.resolve() if args.runtime_dir else (root / ".mipdelta" / "runtime")

        if args.audit_repo:
            return _run_audit_repo(
                root=root,
                runtime_dir=runtime_dir,
                max_bytes=args.max_bytes,
                output_format=output_format,
                fail_on_findings=args.fail_on_findings,
                review=args.review,
                review_model=args.review_model,
                min_confidence=args.min_confidence,
            )

        if args.run_pytest or args.check_git or args.check_merge:
            if args.check_merge:
                baseline = _resolve_merge_base(root, args.base_ref)
                effective_base_ref = args.base_ref or baseline[1]
                source = "check-merge"
            else:
                effective_base_ref = args.base_ref or "HEAD"
                baseline = _git_baseline(root, effective_base_ref)
                source = "check-git"
            kwargs = {
                "root": root,
                "base_ref": effective_base_ref,
                "baseline": baseline,
                "runtime_dir": runtime_dir,
                "max_bytes": args.max_bytes,
                "output_format": output_format,
                "fail_on_findings": args.fail_on_findings,
                "ledger_path": args.ledger.resolve() if args.ledger else None,
                "show_open": args.open,
                "enable": args.enable,
                "review": args.review,
                "review_model": args.review_model,
                "min_confidence": args.min_confidence,
            }
            if args.run_pytest:
                return _run_monitored_pytest(pytest_args=args.pytest_args, **kwargs)
            return _run_git_check(source=source, **kwargs)

        new_text = _decode_source(args.write_path, args.candidate_file.read_bytes())
        _check_source_syntax(args.write_path, new_text)
        files = _load_python_tree(root)
        cache = _CheckingCache([args.write_path])
        stubs = _check_stubs(files, cache)
        session = DeltaSession.from_workspace(
            {p: text for p, text in files.items() if not p.endswith(".pyi")},
            cache=cache,
            stub_texts=stubs,
            max_advisory_bytes=250 if args.max_bytes is None else args.max_bytes,
            enable=args.enable,
        )
        session.add_runtime_edges(_load_runtime_edges(runtime_dir))
        res = session.apply_write(args.write_path, new_text)
        actual_delta = session.actual_delta(
            opened=session.open_obligations(),
            discharged=(),
        )
        filtered_ranked_list, filtered_out = filter_findings_by_confidence(
            res.ranked_findings, args.min_confidence
        )
        filtered_ranked = tuple(filtered_ranked_list)
        review_result: ReviewResult | None = None
        advisory_budget = 250 if args.max_bytes is None else args.max_bytes
        advisory_text = (
            format_advisory(filtered_ranked, max_bytes=advisory_budget) if filtered_ranked else ""
        )
        failing = bool(filtered_ranked)
        if args.review and filtered_ranked:
            after_sources = {**files, args.write_path: new_text}

            def _candidate_anchor(finding: Finding) -> str:
                text = after_sources.get(finding.path)
                facts = cache.load(finding.path, text) if text is not None else None
                return enclosing_function(facts, finding.start_line)

            review_result = review_findings(
                findings=filtered_ranked,
                anchor_for=_candidate_anchor,
                after_sources=after_sources,
                diff_text=unified_diff_for_pair(args.write_path, files.get(args.write_path), new_text),
                subject=f"candidate edit {args.write_path}",
                model=args.review_model,
                cache=cache,
                actual_delta=actual_delta,
            )
            advisory_text, failing = _apply_review_outcome(advisory_text, failing, review_result)
    except (AnalysisError, ReviewError, OSError) as exc:
        return _report_error(exc, as_json)

    payload: dict[str, Any] = {
        "path": res.path,
        "before_sha256": res.before_sha256,
        "after_sha256": res.after_sha256,
        "content_changed": res.content_changed,
        "skipped_unparsed_paths": sorted(cache.skipped),
        "cross_file_triggered": res.cross_file_triggered,
        "parses_executed": res.parses_executed,
        "candidate_calls_inspected": res.candidate_calls_inspected,
        "advisory_text": advisory_text,
        "advisory_utf8_bytes": len(advisory_text.encode("utf-8")),
        "wall_ms": round(res.wall_seconds * 1000.0, 3),
        "min_confidence": args.min_confidence,
        "filtered_out_findings_count": filtered_out,
        "confidence_counts": confidence_tier_counts(filtered_ranked),
        "findings": [_finding_json(f) for f in filtered_ranked],
        "actual_delta": actual_delta,
    }
    if review_result is not None:
        payload["review"] = review_result.to_dict()
    _emit_cli_output(output_format, payload, advisory_text, sorted(cache.skipped))
    return 1 if (args.fail_on_findings and failing) else 0


if __name__ == "__main__":
    raise SystemExit(main_cli())

"""Zero-dependency Stage-2 LLM micro-triage for mip-delta findings.

Runs ONLY when deterministic Stage 1 emits candidate findings, using either:
1. Google Gemini GenerateContent API over stdlib urllib (`GEMINI_API_KEY` or `GOOGLE_API_KEY`), or
2. OpenAI / Codex Chat Completions API over stdlib urllib (`OPENAI_API_KEY`).
"""
from __future__ import annotations

import difflib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Mapping

from .cache import FactCache
from .delta import rank_findings
from .ledger import enclosing_function
from .model import Finding, FunctionFact

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
DEFAULT_OPENAI_MODEL = "gpt-4.1-mini"
DEFAULT_API_MODEL = DEFAULT_GEMINI_MODEL
MAX_DIFF_CHARS = 45_000
MAX_UNIQUE_SITES = 12
MAX_SNIPPETS = 8
MAX_CALLEE_SNIPPETS = 2
MAX_SNIPPET_LINES = 100
MAX_SNIPPET_CHARS = 3_200

REVIEW_SYSTEM_PROMPT = """You are a strict, concise Stage-2 triage reviewer for `mip-delta`, a Python cross-file contract checker.
Stage 1 flagged candidate cross-file or contract issues (unused newly added parameter, unforwarded optional parameter in a delegating wrapper, dead `self.<param>` attribute store, subclass/base override mismatch, removed callable still referenced, async/coroutine or return-arity mismatch at caller, or newly raised exception not caught by caller).
Given the commit/edit summary, canonical structural delta (deterministic AST ground truth when present), changed test filenames, production `.py` diff, Stage-1 advisories, and post-change code snippets at the flagged sites, classify into ONE verdict:
- `confirm_omission`: concrete evidence in the diff and snippets shows a real bug, missing caller/override update, unforwarded option across sibling wrappers, dead newly-added parameter/store, unhandled runtime break, or broken async call (unawaited, dropped, or execution-timing-shifted, e.g., eager-to-deferred coroutine/async execution).
- `review_worthy`: ambiguous contract seam with real risk (including uncertain execution-timing shifts, async coroutine deferral, or cross-file behavioral risk) that warrants a developer's quick look even if it might turn out intentional.
- `suppress_false_alarm`: Stage-1 alert is clearly benign, intentional, name-shadowed, dynamically handled (`*args`/`**kwargs`/`locals()`), compat-preserved, or otherwise false.

Treat the deterministic `CANONICAL STRUCTURAL DELTA` and actual code diff/snippets as ground truth over any commit subject or author summary claim.
Treat a newly async target whose calls changed from eager execution to deferred storage/teardown awaiting as at least `review_worthy` (or `confirm_omission` if batch/callback timing visibly regresses), never as benign merely because the coroutine is awaited later.
Also check carefully for common static-AST false positives before confirming:
- Local variable shadowing or unrelated same-named symbol in a different class/scope.
- Deliberate fixed-policy wrapper where a convenience helper is meant to pin an option rather than forward it.
- Compatible overrides where defaulted optional kwargs do not break callers, or override divergence is deliberate.
- Re-exported/aliased symbols still present under the same name, or parameters kept intentionally for interface compatibility."""

REVIEW_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "verdict": {
            "type": "string",
            "enum": ["confirm_omission", "review_worthy", "suppress_false_alarm"],
        },
        "reason": {
            "type": "string",
            "description": "One or two concise sentences grounded in the diff and snippets.",
        },
    },
    "required": ["verdict", "reason"],
    "additionalProperties": False,
}

# Gemini responseSchema subset (omit additionalProperties for strict compatibility)
_REVIEW_GEMINI_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "verdict": {
            "type": "STRING",
            "enum": ["confirm_omission", "review_worthy", "suppress_false_alarm"],
        },
        "reason": {"type": "STRING"},
    },
    "required": ["verdict", "reason"],
}


class ReviewError(ValueError):
    """Stage-2 micro-triage could not complete."""


@dataclass(frozen=True)
class ReviewResult:
    """Outcome of Stage-2 triage for non-empty Stage-1 findings."""

    verdict: str
    reason: str
    backend: str
    model: str
    wall_ms: float
    cost_usd: float | None = None

    @property
    def suppressed(self) -> bool:
        return self.verdict == "suppress_false_alarm"

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "verdict": self.verdict,
            "suppressed": self.suppressed,
            "reason": self.reason,
            "backend": self.backend,
            "model": self.model,
            "wall_ms": self.wall_ms,
        }
        if self.cost_usd is not None:
            payload["cost_usd"] = self.cost_usd
        return payload


def _is_test_or_support(path: str) -> bool:
    parts = path.replace("\\", "/").lower().split("/")
    leaf = parts[-1]
    if parts[0] in {"docs", "doc", "examples", "benchmarks", "scripts", "tasks"}:
        return True
    return (
        any(part in {"tests", "test", "testing"} for part in parts[:-1])
        or leaf.startswith("test_")
        or leaf.endswith("_test.py")
        or leaf in {"conftest.py", "tasks.py"}
    )


def _numbered_slice(text: str, start_line: int, end_line: int) -> str:
    lines = text.splitlines()
    start = max(1, start_line)
    end = min(len(lines), end_line)
    return "\n".join(f"{idx:4d}: {lines[idx - 1]}" for idx in range(start, end + 1))


def _extract_imports(text: str, limit: int = 25) -> str:
    picked = []
    for idx, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if idx <= 120 and (stripped.startswith("import ") or stripped.startswith("from ")):
            picked.append(f"{idx:4d}: {line}")
            if len(picked) >= limit:
                break
    return "\n".join(picked)


def _extract_snippet(
    cache: FactCache,
    path: str,
    text: str,
    line: int,
    anchor: str,
    *,
    max_lines: int = MAX_SNIPPET_LINES,
    from_top: bool = False,
) -> dict[str, Any]:
    facts = cache.load(path, text)
    fn_key = anchor or enclosing_function(facts, line)
    fn = facts.functions.get(fn_key) if fn_key else None
    if fn is not None:
        span_start, span_end = fn.line, fn.end_line
        if span_end - span_start + 1 > max_lines:
            if from_top:
                span_start = fn.line
                span_end = min(fn.end_line, span_start + max_lines - 1)
            else:
                half = max_lines // 2
                span_start = max(fn.line, line - half)
                span_end = min(fn.end_line, span_start + max_lines - 1)
    else:
        span_start, span_end = max(1, line - 20), line + 20
    code = _numbered_slice(text, span_start, span_end)
    if len(code) > MAX_SNIPPET_CHARS:
        if from_top:
            code = code[:MAX_SNIPPET_CHARS] + "\n... [snippet truncated]"
        else:
            code = _trim_code_around_focus(code, span_start, line, MAX_SNIPPET_CHARS)
    return {
        "path": path,
        "anchor": fn_key or f"<module:{line}>",
        "focus_line": line,
        "span": [span_start, span_end],
        "imports": _extract_imports(text),
        "code": code,
    }


def _trim_code_around_focus(code: str, span_start: int, focus_line: int, max_chars: int) -> str:
    """Trim an oversized numbered snippet symmetrically around `focus_line` so the flagged line is never clipped."""
    lines = code.splitlines()
    if not lines:
        return code[:max_chars]
    focus_idx = max(0, min(len(lines) - 1, focus_line - span_start))
    prefix_note = "... [leading lines omitted]\n"
    suffix_note = "\n... [snippet truncated]"
    budget = max(80, max_chars - len(prefix_note) - len(suffix_note))

    lo = focus_idx
    hi = focus_idx
    focus_text = lines[focus_idx]
    if len(focus_text) > budget:
        focus_text = focus_text[:budget]
    used = len(focus_text)
    selected_focus = [focus_text]

    before: list[str] = []
    after: list[str] = []
    while lo > 0 or hi < len(lines) - 1:
        progressed = False
        if lo > 0:
            cand = lines[lo - 1]
            if used + len(cand) + 1 <= budget:
                before.append(cand)
                used += len(cand) + 1
                lo -= 1
                progressed = True
        if hi < len(lines) - 1:
            cand = lines[hi + 1]
            if used + len(cand) + 1 <= budget:
                after.append(cand)
                used += len(cand) + 1
                hi += 1
                progressed = True
        if not progressed:
            break

    body = "\n".join([*reversed(before), *selected_focus, *after])
    if lo > 0:
        body = prefix_note + body
    if hi < len(lines) - 1:
        body = body + suffix_note
    return body


_CALLEE_CONTRACT_RE = re.compile(r"\bcalls ([A-Za-z_][A-Za-z0-9_.]*) without forwarding\b")
_DIFF_GIT_HEADER_RE = re.compile(r"^diff --git a/(.+?) b/(.+)$")
_DIFF_MINUS_HEADER_RE = re.compile(r"^--- (?:a/)?(.+)$")


def _find_function_in_sources(
    cache: FactCache, after_sources: Mapping[str, str], qualname: str
) -> tuple[str, FunctionFact] | None:
    for path in sorted(after_sources):
        facts = cache.load(path, after_sources[path])
        if facts.parse_error is not None:
            continue
        fn = facts.functions.get(qualname)
        if fn is not None:
            return path, fn
    return None


def _group_findings(
    findings: Iterable[Finding],
    anchor_for: Callable[[Finding], str],
) -> tuple[list[dict[str, Any]], int]:
    rows = rank_findings(findings)
    grouped: list[dict[str, Any]] = []
    seen: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for finding in rows:
        anchor = anchor_for(finding)
        key = (finding.detector, finding.symbol, finding.path, anchor)
        if key not in seen:
            item = {
                "detector": finding.detector,
                "symbol": finding.symbol,
                "path": finding.path,
                "line": finding.start_line,
                "anchor": anchor,
                "evidence": "; ".join(finding.evidence),
                "site_count_in_group": 1,
                "lines": [finding.start_line],
            }
            seen[key] = item
            grouped.append(item)
        else:
            seen[key]["site_count_in_group"] += 1
            if finding.start_line not in seen[key]["lines"] and len(seen[key]["lines"]) < 6:
                seen[key]["lines"].append(finding.start_line)
    return grouped[:MAX_UNIQUE_SITES], len(rows)


def _split_unified_diff_sections(diff_text: str) -> list[tuple[str | None, str]]:
    lines = diff_text.splitlines(keepends=True)
    if not lines:
        return []
    sections: list[tuple[str | None, list[str]]] = []
    current_path: str | None = None
    current_lines: list[str] = []

    def _flush() -> None:
        if current_lines:
            sections.append((current_path, current_lines[:]))
            current_lines.clear()

    idx = 0
    while idx < len(lines):
        line = lines[idx]
        git_match = _DIFF_GIT_HEADER_RE.match(line.rstrip("\r\n"))
        if git_match:
            _flush()
            current_path = git_match.group(2).strip()
            current_lines.append(line)
            idx += 1
            continue
        if (
            line.startswith("--- ")
            and idx + 1 < len(lines)
            and lines[idx + 1].startswith("+++ ")
            and not any(existing.startswith("diff --git ") for existing in current_lines)
        ):
            _flush()
            plus_line = lines[idx + 1].rstrip("\r\n")[4:].strip()
            if plus_line.startswith("b/"):
                plus_line = plus_line[2:]
            minus_match = _DIFF_MINUS_HEADER_RE.match(line.rstrip("\r\n"))
            minus_path = minus_match.group(1).strip() if minus_match else ""
            current_path = plus_line if plus_line and plus_line != "/dev/null" else minus_path
            current_lines.append(line)
            current_lines.append(lines[idx + 1])
            idx += 2
            continue
        current_lines.append(line)
        idx += 1
    _flush()
    return [(path, "".join(buf)) for path, buf in sections]


def _cap_diff(diff_text: str, *, priority_paths: Iterable[str] = ()) -> str:
    if len(diff_text) <= MAX_DIFF_CHARS:
        return diff_text
    flagged = {p.replace("\\", "/") for p in priority_paths if p}
    if flagged:
        sections = _split_unified_diff_sections(diff_text)
        if len(sections) > 1:
            prioritized = [text for path, text in sections if path and path.replace("\\", "/") in flagged]
            others = [text for path, text in sections if not path or path.replace("\\", "/") not in flagged]
            if prioritized:
                diff_text = "".join([*prioritized, *others])
    if len(diff_text) <= MAX_DIFF_CHARS:
        return diff_text
    return diff_text[:MAX_DIFF_CHARS] + f"\n... [truncated after {MAX_DIFF_CHARS} of {len(diff_text)} chars] ...\n"


def _format_actual_delta_block(actual_delta: Mapping[str, Any]) -> list[str]:
    sigs = [str(s) for s in actual_delta.get("mutated_signatures") or ()]
    raises = [str(r) for r in actual_delta.get("new_raises") or ()]
    opened = [str(x) for x in actual_delta.get("opened_obligations") or ()]
    discharged = [str(x) for x in actual_delta.get("discharged_obligations") or ()]
    open_count = actual_delta.get("open_count")
    lines = ["", "=== CANONICAL STRUCTURAL DELTA (GROUND TRUTH) ==="]
    lines.append("Mutated signatures: " + (", ".join(sigs[:12]) + (f" (+{len(sigs) - 12})" if len(sigs) > 12 else "") if sigs else "(none)"))
    lines.append("New raises: " + (", ".join(raises[:10]) + (f" (+{len(raises) - 10})" if len(raises) > 10 else "") if raises else "(none)"))
    lines.append(
        f"Obligations: open_count={open_count if open_count is not None else 0}, "
        f"opened={len(opened)}, discharged={len(discharged)}"
    )
    return lines


def format_review_prompt(
    *,
    findings: Iterable[Finding],
    anchor_for: Callable[[Finding], str],
    after_sources: Mapping[str, str],
    diff_text: str,
    changed_test_files: Iterable[str] = (),
    subject: str = "(uncommitted workspace edit)",
    cache: FactCache | None = None,
    actual_delta: Mapping[str, Any] | None = None,
) -> str:
    """Build a bounded, self-contained prompt bundle for Stage-2 triage."""
    fact_cache = cache if cache is not None else FactCache()
    grouped, total_raw = _group_findings(findings, anchor_for)
    tests = sorted(changed_test_files)
    tests_text = ", ".join(tests) if tests else "(none)"
    parts = [
        f"Subject: {subject}",
        f"Changed test/support .py files: {tests_text}",
    ]
    if actual_delta is not None:
        parts.extend(_format_actual_delta_block(actual_delta))
    parts.extend(
        [
            "",
            f"=== STAGE-1 FINDINGS ({total_raw} raw sites, showing {len(grouped)} grouped) ===",
        ]
    )
    for idx, row in enumerate(grouped, 1):
        lines_str = ",".join(str(x) for x in row["lines"])
        parts.append(
            f"{idx}. [{row['detector']}] {row['path']}:{lines_str} "
            f"(anchor={row['anchor'] or '<module>'}, symbol={row['symbol']}, sites={row['site_count_in_group']}) "
            f"-- {row['evidence']}"
        )

    callee_contracts: list[tuple[str, str, FunctionFact]] = []
    seen_callees: set[tuple[str, str]] = set()
    for row in grouped:
        match = _CALLEE_CONTRACT_RE.search(row["evidence"])
        if match is None:
            continue
        target_qualname = match.group(1)
        located = _find_function_in_sources(fact_cache, after_sources, target_qualname)
        if located is None:
            continue
        target_path, target_fn = located
        target_key = (target_path, target_qualname)
        if target_key not in seen_callees:
            seen_callees.add(target_key)
            callee_contracts.append((target_path, target_qualname, target_fn))
            if len(callee_contracts) >= MAX_CALLEE_SNIPPETS:
                break

    site_budget = max(1, MAX_SNIPPETS - len(callee_contracts))
    parts.append("")
    parts.append("=== POST-CHANGE SNIPPETS AT FLAGGED SITES ===")
    seen_targets: set[tuple[str, str]] = set()
    snippet_count = 0
    for row in grouped:
        if snippet_count >= site_budget:
            break
        target = (row["path"], row["anchor"])
        if target in seen_targets:
            continue
        seen_targets.add(target)
        text = after_sources.get(row["path"])
        if text is None:
            continue
        snip = _extract_snippet(fact_cache, row["path"], text, row["line"], row["anchor"])
        parts.append(f"--- {snip['path']} :: {snip['anchor']} (focus line {snip['focus_line']}) ---")
        if snip["imports"]:
            parts.append("Top imports:\n" + snip["imports"])
        parts.append(f"Lines {snip['span'][0]}-{snip['span'][1]}:\n" + snip["code"])
        snippet_count += 1
    for target_path, target_qualname, target_fn in callee_contracts:
        if snippet_count >= MAX_SNIPPETS:
            break
        target_key = (target_path, target_qualname)
        if target_key in seen_targets:
            continue
        seen_targets.add(target_key)
        snip = _extract_snippet(
            fact_cache,
            target_path,
            after_sources[target_path],
            target_fn.line,
            target_qualname,
            max_lines=min(45, MAX_SNIPPET_LINES),
            from_top=True,
        )
        parts.append(f"--- {snip['path']} :: {target_qualname} [callee contract] (focus line {target_fn.line}) ---")
        if snip["imports"]:
            parts.append("Top imports:\n" + snip["imports"])
        parts.append(f"Lines {snip['span'][0]}-{snip['span'][1]}:\n" + snip["code"])
        snippet_count += 1
    if snippet_count == 0:
        parts.append("(no post-change site snippets available)")

    parts.append("")
    parts.append("=== PRODUCTION .PY DIFF ===")
    priority_paths = [row["path"] for row in grouped]
    parts.append(_cap_diff(diff_text.strip(), priority_paths=priority_paths) or "(empty diff)")
    return "\n".join(parts)


def unified_diff_for_pair(path: str, before_text: str | None, after_text: str | None) -> str:
    """Compute a unified diff for a single candidate file without invoking Git."""
    before_lines = (before_text or "").splitlines(keepends=True)
    after_lines = (after_text or "").splitlines(keepends=True)
    return "".join(
        difflib.unified_diff(
            before_lines,
            after_lines,
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
            n=3,
        )
    )


def _validate_structured(data: Any) -> tuple[str, str]:
    if not isinstance(data, dict):
        raise ReviewError(f"Expected JSON object from reviewer, got {type(data).__name__}")
    verdict = data.get("verdict")
    reason = data.get("reason")
    if verdict not in {"confirm_omission", "review_worthy", "suppress_false_alarm"}:
        raise ReviewError(f"Invalid review verdict: {verdict!r}")
    if not isinstance(reason, str):
        raise ReviewError("Review response missing string 'reason'")
    return verdict, reason.strip()


def _estimate_gemini_cost(usage: Mapping[str, Any]) -> float | None:
    inp = usage.get("promptTokenCount")
    out = usage.get("candidatesTokenCount")
    if not isinstance(inp, int) or not isinstance(out, int):
        return None
    # Gemini 2.5 Flash indicative list rates ($0.15/MTok input, $0.60/MTok output).
    return round((inp * 0.15 + out * 0.60) / 1_000_000, 6)


def _estimate_openai_cost(usage: Mapping[str, Any]) -> float | None:
    inp = usage.get("prompt_tokens")
    out = usage.get("completion_tokens")
    if not isinstance(inp, int) or not isinstance(out, int):
        return None
    # GPT-4.1-mini indicative list rates ($0.40/MTok input, $1.60/MTok output).
    return round((inp * 0.40 + out * 1.60) / 1_000_000, 6)


def _gemini_api_key() -> str:
    return (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()


def _openai_api_key() -> str:
    return (os.environ.get("OPENAI_API_KEY") or "").strip()


def _select_provider(chosen_model: str | None) -> tuple[str, str, str]:
    """Return `(backend, api_key, model)` preferring explicit model prefix, then Gemini, then OpenAI."""
    gemini_key = _gemini_api_key()
    openai_key = _openai_api_key()
    model_low = (chosen_model or "").lower()

    if model_low.startswith(("gpt-", "o1", "o3", "o4", "codex")) and openai_key:
        return "openai_api", openai_key, chosen_model or DEFAULT_OPENAI_MODEL
    if model_low.startswith("gemini-") and gemini_key:
        return "gemini_api", gemini_key, chosen_model or DEFAULT_GEMINI_MODEL
    if gemini_key:
        return "gemini_api", gemini_key, chosen_model or DEFAULT_GEMINI_MODEL
    if openai_key:
        return "openai_api", openai_key, chosen_model or DEFAULT_OPENAI_MODEL
    raise ReviewError(
        "Stage-2 --review requires GEMINI_API_KEY (or GOOGLE_API_KEY) or OPENAI_API_KEY in the environment."
    )


def _call_gemini_structured(
    prompt: str,
    *,
    system_prompt: str,
    gemini_schema: Mapping[str, Any],
    api_key: str,
    model: str,
    timeout_s: float,
) -> tuple[dict[str, Any], str, str, float | None]:
    default_url = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(model, safe='')}:generateContent"
    base_url = os.environ.get("MIPDELTA_GEMINI_URL", default_url)
    sep = "&" if "?" in base_url else "?"
    url = f"{base_url}{sep}key={urllib.parse.quote(api_key, safe='')}"
    body = json.dumps(
        {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "maxOutputTokens": 350,
                "temperature": 0.0,
                "responseMimeType": "application/json",
                "responseSchema": dict(gemini_schema),
            },
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise ReviewError(f"Gemini review API HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ReviewError(f"Gemini review API request failed: {exc}") from exc
    try:
        payload = json.loads(raw)
        text = payload["candidates"][0]["content"]["parts"][0]["text"]
        structured = json.loads(text)
    except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
        raise ReviewError(f"Invalid structured output from Gemini review API: {exc}") from exc
    cost = _estimate_gemini_cost(payload.get("usageMetadata") or {})
    return structured, "gemini_api", str(payload.get("modelVersion") or model), cost


def _call_openai_structured(
    prompt: str,
    *,
    system_prompt: str,
    schema_name: str,
    json_schema: Mapping[str, Any],
    api_key: str,
    model: str,
    timeout_s: float,
) -> tuple[dict[str, Any], str, str, float | None]:
    url = os.environ.get("MIPDELTA_OPENAI_URL", "https://api.openai.com/v1/chat/completions")
    body = json.dumps(
        {
            "model": model,
            "max_completion_tokens": 350,
            "temperature": 0.0,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "strict": True,
                    "schema": dict(json_schema),
                },
            },
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "content-type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise ReviewError(f"OpenAI review API HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ReviewError(f"OpenAI review API request failed: {exc}") from exc
    try:
        payload = json.loads(raw)
        content = payload["choices"][0]["message"]["content"]
        structured = json.loads(content)
    except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
        raise ReviewError(f"Invalid structured output from OpenAI review API: {exc}") from exc
    cost = _estimate_openai_cost(payload.get("usage") or {})
    return structured, "openai_api", str(payload.get("model") or model), cost


def review_findings(
    *,
    findings: Iterable[Finding],
    anchor_for: Callable[[Finding], str],
    after_sources: Mapping[str, str],
    diff_text: str,
    changed_test_files: Iterable[str] = (),
    subject: str = "(uncommitted workspace edit)",
    model: str | None = None,
    timeout_s: float = 60.0,
    cache: FactCache | None = None,
    transport: Callable[[str, str], ReviewResult] | None = None,
    actual_delta: Mapping[str, Any] | None = None,
) -> ReviewResult:
    """Run Stage-2 triage on non-empty Stage-1 findings via Gemini or OpenAI/Codex API."""
    rows = list(findings)
    if not rows:
        raise ValueError("review_findings requires non-empty Stage-1 findings")
    prompt = format_review_prompt(
        findings=rows,
        anchor_for=anchor_for,
        after_sources=after_sources,
        diff_text=diff_text,
        changed_test_files=changed_test_files,
        subject=subject,
        cache=cache,
        actual_delta=actual_delta,
    )
    chosen_model = model or os.environ.get("MIPDELTA_REVIEW_MODEL")
    if transport is not None:
        return transport(prompt, chosen_model or DEFAULT_GEMINI_MODEL)

    t0 = time.perf_counter()
    backend, api_key, eff_model = _select_provider(chosen_model)
    if backend == "gemini_api":
        structured, used_backend, used_model, cost = _call_gemini_structured(
            prompt,
            system_prompt=REVIEW_SYSTEM_PROMPT,
            gemini_schema=_REVIEW_GEMINI_SCHEMA,
            api_key=api_key,
            model=eff_model,
            timeout_s=timeout_s,
        )
    else:
        structured, used_backend, used_model, cost = _call_openai_structured(
            prompt,
            system_prompt=REVIEW_SYSTEM_PROMPT,
            schema_name="mipdelta_review",
            json_schema=REVIEW_SCHEMA,
            api_key=api_key,
            model=eff_model,
            timeout_s=timeout_s,
        )
    verdict, reason = _validate_structured(structured)
    return ReviewResult(
        verdict=verdict,
        reason=reason,
        backend=used_backend,
        model=used_model,
        wall_ms=round((time.perf_counter() - t0) * 1000.0, 3),
        cost_usd=cost,
    )


def format_review_advisory(advisory: str, review: ReviewResult) -> str:
    """Append the compact Stage-2 verdict line below the Stage-1 advisory."""
    if not advisory:
        return f"[mip-delta:review {review.verdict}] {review.reason}"
    return f"{advisory}\n[mip-delta:review {review.verdict}] {review.reason}"


# ---------------------------------------------------------------------------
# Track R1: Cold-Audit Bounded Two-Stage Micro-Triage
# ---------------------------------------------------------------------------

FP_ROOT_CAUSE_TAGS: tuple[str, ...] = (
    "alt_auth_barrier",
    "solidity_constant_or_immutable",
    "inline_assembly_or_delegatecall",
    "intentional_state_sync_deferral",
    "external_base_consumer",
    "unexercised_dead_param",
    "interface_parity_param",
    "intentional_policy_wrapper",
    "dynamic_read_or_reflection",
    "snapshot_truncation",
    "parser_or_ast_misresolution",
    "other",
)

MAX_COLD_SNIPPETS = 12
MAX_COLD_PROMPT_CHARS = 18_000

COLD_TRIAGE_SYSTEM_PROMPT = """You are a strict Stage-2 micro-triage reviewer for cold-snapshot static audit findings from `mipcode` (Python, Solidity, Rust/Anchor).
Given a single Stage-1 finding and bounded localized code snippets around the flagged site (plus optional callee/sibling context), decide whether the finding should be prioritized for deep verification/drafting or suppressed as a false alarm:
- `confirm_omission`: Concrete evidence in the provided source shows a real bug (e.g., parameter accepted and silently dropped before calling the callee, dead `self.<param>` store with clear broken behavior, missing security guard/modifier with real unauthorized path, or wrong rounding polarity).
- `review_worthy`: Plausible bug or insufficient context in the bounded snippet to prove benignness; needs full repository / cross-file verification before drafting or dismissing.
- `suppress_false_alarm`: Code in the provided snippet clearly proves the finding is benign/intentional/false (e.g., parameter read dynamically via `locals()`/`getattr`/`**kwargs`, deliberate fixed-policy wrapper with documented intent, interface/ABC parity signature, alternative authorization guard on the same path, Solidity constant/immutable used by assembly/inheritance, or intentional state-sync deferral).

When returning `suppress_false_alarm`, set `fp_root_cause_hint` to the best-matching controlled tag; otherwise set `fp_root_cause_hint` to `""`.
Keep governing site/path, current behavior, proposed-edit effect, and contract compliance distinct when judging — do not conflate a matching output with the right governing path or an unresolved path with a safe dismissal.
Keep `reason` concise (<= 280 chars), grounded strictly in the provided lines."""

COLD_TRIAGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "verdict": {
            "type": "string",
            "enum": ["confirm_omission", "review_worthy", "suppress_false_alarm"],
        },
        "fp_root_cause_hint": {
            "type": "string",
            "enum": ["", *FP_ROOT_CAUSE_TAGS],
        },
        "reason": {
            "type": "string",
            "description": "Concise factual justification grounded in the provided code (<= 280 chars).",
        },
    },
    "required": ["verdict", "fp_root_cause_hint", "reason"],
    "additionalProperties": False,
}

_COLD_TRIAGE_GEMINI_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "verdict": {
            "type": "STRING",
            "enum": ["confirm_omission", "review_worthy", "suppress_false_alarm"],
        },
        "fp_root_cause_hint": {
            "type": "STRING",
            "enum": ["", *FP_ROOT_CAUSE_TAGS],
        },
        "reason": {"type": "STRING"},
    },
    "required": ["verdict", "fp_root_cause_hint", "reason"],
}

_VERDICT_PRIORITY = {
    "confirm_omission": 0,
    "review_worthy": 1,
    "suppress_false_alarm": 2,
}
_CONFIDENCE_PRIORITY = {"high": 0, "medium": 1, "candidate": 2, "low": 3}


@dataclass(frozen=True)
class MicroTriageItem:
    """Single candidate verdict from bounded Stage-2 cold-audit micro-triage."""

    candidate_id: str
    detector: str
    symbol: str
    path: str
    confidence: str
    verdict: str
    fp_root_cause_hint: str
    reason: str
    backend: str
    model: str
    wall_ms: float
    cost_usd: float | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "candidate_id": self.candidate_id,
            "detector": self.detector,
            "symbol": self.symbol,
            "path": self.path,
            "confidence": self.confidence,
            "verdict": self.verdict,
            "fp_root_cause_hint": self.fp_root_cause_hint,
            "reason": self.reason,
            "backend": self.backend,
            "model": self.model,
            "wall_ms": self.wall_ms,
        }
        if self.cost_usd is not None:
            out["cost_usd"] = self.cost_usd
        if self.error:
            out["error"] = self.error
        return out


@dataclass(frozen=True)
class MicroTriageBatchResult:
    """Prioritized batch outcome across cold-audit candidates."""

    items: tuple[MicroTriageItem, ...]
    counts_by_verdict: dict[str, int]
    total_cost_usd: float
    total_wall_ms: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "items": [it.to_dict() for it in self.items],
            "counts_by_verdict": dict(self.counts_by_verdict),
            "total_cost_usd": round(self.total_cost_usd, 6),
            "total_wall_ms": round(self.total_wall_ms, 3),
        }


_COLD_WRAPPER_EVIDENCE_RE = re.compile(
    r"calls\s+([A-Za-z_][A-Za-z0-9_.]*)\s+without forwarding(?:\s+optional parameter\s+([A-Za-z_][A-Za-z0-9_]*))?"
)
_COLD_STORE_EVIDENCE_RE = re.compile(r"\bparameter\s+([A-Za-z_][A-Za-z0-9_]*)\s+is only stored on self\.")
_COLD_SOL_PARAM_EVIDENCE_RE = re.compile(r"\bparameter\s+([A-Za-z_][A-Za-z0-9_]*)\s+of\s+[A-Za-z0-9_$.]+")


def _extract_cold_param_and_callee(evidence: str) -> tuple[str, str]:
    """Extract `(param_name, callee_short_name)` from Stage-1 evidence prose."""
    text = evidence or ""
    wm = _COLD_WRAPPER_EVIDENCE_RE.search(text)
    if wm:
        callee = wm.group(1).rsplit(".", 1)[-1]
        param = wm.group(2) or ""
        return param, callee
    sm = _COLD_STORE_EVIDENCE_RE.search(text)
    if sm:
        return sm.group(1), ""
    pm = _COLD_SOL_PARAM_EVIDENCE_RE.search(text)
    if pm:
        return pm.group(1), ""
    return "", ""


def _cold_neighbor_seeds(
    *,
    path: str,
    symbol: str,
    param: str,
    callee: str,
    start_line: int,
    extra_files: Mapping[str, list[str]],
) -> list[tuple[str, int]]:
    """Cheap lexical witness discovery across companion files (`use`, `callee`, `caller`, `sibling`)."""
    if not param:
        return []
    owner = symbol.removesuffix(".__init__").split(".")[-1]
    calling_re = re.compile(rf"\b{re.escape(owner)}\s*\(") if owner else None
    peer_re = re.compile(rf"\b{re.escape(callee or param)}\s*\(")
    mention_re = re.compile(rf"\b{re.escape(param)}\b")
    buckets: dict[str, list[tuple[int, int, int, str, int]]] = {
        "use": [],
        "callee": [],
        "caller": [],
        "sibling": [],
    }

    def _add(kind: str, fpath: str, lineno: int, priority: int = 1) -> None:
        buckets[kind].append((priority, 0 if fpath == path else 1, 1 if "test" in fpath.lower() else 0, fpath, lineno))

    for fpath in sorted(extra_files):
        lines = extra_files[fpath]
        for idx, line in enumerate(lines):
            lineno = idx + 1
            if fpath == path and lineno == start_line:
                continue
            if param not in line and (not owner or owner not in line) and (not callee or callee not in line):
                continue
            stripped = line.lstrip()
            if stripped.startswith(("#", "//")):
                continue
            is_def = stripped.startswith(("def ", "async def ", "function ", "modifier "))
            if not is_def and calling_re is not None and owner in line and calling_re.search(line):
                _add("caller", fpath, lineno, 0 if mention_re.search(line) else 1)
            if callee and callee in line and peer_re.search(line):
                if not is_def:
                    _add("sibling", fpath, lineno, 0 if mention_re.search(line) else 1)
                    continue
                indent = len(line) - len(stripped)
                uses: list[int] = []
                for k in range(idx + 1, min(len(lines), idx + 161)):
                    inner = lines[k].lstrip()
                    if inner.startswith(("def ", "class ", "async def ")) and (len(lines[k]) - len(inner) <= indent):
                        break
                    if mention_re.search(inner) and not inner.startswith("#"):
                        uses.append(k + 1)
                _add("callee", fpath, lineno, 0 if uses or mention_re.search(line) else 1)
                for uline in uses[:3]:
                    _add("use", fpath, uline, 1)
            elif not callee and param in line and mention_re.search(line):
                if re.search(rf"\.{re.escape(param)}\b\s*(?::[^=]+)?=(?!=)", line):
                    continue
                if f".{param}" in line or is_def:
                    _add("callee", fpath, lineno, 1)
                    _add("use", fpath, lineno, 1)
                elif "=" in line:
                    _add("sibling", fpath, lineno, 1)

    ordered: list[tuple[str, int]] = []
    for role in ("use", "callee", "caller", "sibling"):
        top = sorted(buckets[role])[: (2 if role == "use" else 1)]
        for *_, fpath, lineno in top:
            pair = (fpath, lineno)
            if pair not in ordered:
                ordered.append(pair)
    return ordered


def _expand_around_line(file_lines: Mapping[str, list[str]], fpath: str, lineno: int, radius: int = 160):
    lines = file_lines[fpath]
    yield fpath, lineno
    for dist in range(1, radius + 1):
        for cand in (lineno - dist, lineno + dist):
            if 1 <= cand <= len(lines):
                yield fpath, cand


def build_cold_triage_snippets(
    *,
    path: str,
    source: str,
    start_line: int,
    symbol: str = "",
    evidence: str = "",
    extra_files: Mapping[str, str] | None = None,
    max_chars: int = MAX_SNIPPET_CHARS,
    max_snippets: int = MAX_COLD_SNIPPETS,
) -> list[dict[str, str]]:
    """Endpoint-protected + adaptive snippet selector for cold-audit Stage-2 micro-triage.

    Reserves the owning function/method header, named parameter declaration, and
    complete multi-line call or ``self.<param>`` store BEFORE water-filling local
    context within ``max_chars`` per file, keeping ascending line order inside
    each file (Target 22 proven endpoint-protection + source-order winners).
    """
    focal_lines = source.splitlines()
    if not focal_lines:
        return []
    focus = max(1, min(int(start_line or 1), len(focal_lines)))
    file_lines: dict[str, list[str]] = {path: focal_lines}
    if extra_files:
        for epath, esrc in extra_files.items():
            if epath != path and isinstance(esrc, str) and esrc:
                file_lines[epath] = esrc.splitlines()

    param, callee = _extract_cold_param_and_callee(evidence)
    fn_short = symbol.split(".")[-1] if symbol else ""
    def_re = (
        re.compile(rf"^\s*(?:async\s+def|def|function|modifier)\s+{re.escape(fn_short)}\b")
        if fn_short
        else re.compile(r"^\s*(?:async\s+def|def|function|modifier)\s+[A-Za-z_][A-Za-z0-9_]*\b")
    )
    owner_start = next(
        (idx for idx in range(focus, 0, -1) if def_re.match(focal_lines[idx - 1])),
        focus,
    )
    local: list[int] = [focus]
    if param:
        param_re = re.compile(rf"\b{re.escape(param)}\b")
        header_hits: list[int] = []
        for idx in range(owner_start, min(owner_start + 160, len(focal_lines) + 1)):
            raw_line = focal_lines[idx - 1]
            if param_re.search(raw_line):
                header_hits.append(idx)
            code_part = raw_line.split("#", 1)[0].split("//", 1)[0].rstrip()
            if (code_part.endswith(":") and ")" in code_part) or (code_part.endswith("{") and ")" in code_part):
                break
        if header_hits:
            local.append(header_hits[0])
    local.append(owner_start)

    if callee:
        balance = 0
        for idx in range(focus, min(focus + 48, len(focal_lines) + 1)):
            code_part = focal_lines[idx - 1].split("#", 1)[0].split("//", 1)[0]
            local.append(idx)
            balance += code_part.count("(") - code_part.count(")")
            if balance <= 0:
                break
    elif param:
        field_re = re.compile(rf"\bself\.{re.escape(param)}\b")
        for idx in range(owner_start, min(owner_start + 768, len(focal_lines) + 1)):
            if field_re.search(focal_lines[idx - 1]):
                local.append(idx)
        for idx in range(owner_start - 1, 0, -1):
            if focal_lines[idx - 1].lstrip().startswith(("class ", "abstract contract ", "contract ", "library ")):
                local.append(idx)
                break

    seeds: list[tuple[str, int]] = [(path, ln) for ln in dict.fromkeys(local) if 1 <= ln <= len(focal_lines)]
    if extra_files:
        seeds.extend(
            _cold_neighbor_seeds(
                path=path,
                symbol=symbol,
                param=param,
                callee=callee,
                start_line=focus,
                extra_files=file_lines,
            )
        )
    seeds = list(dict.fromkeys(seeds))

    chosen: dict[str, dict[int, str]] = {path: {}}
    used_chars: dict[str, int] = {path: 0}
    seen_pts: set[tuple[str, int]] = set()
    total_chars = 0
    total_budget = min(MAX_COLD_PROMPT_CHARS - 2000, max_chars * max(1, min(max_snippets, MAX_COLD_SNIPPETS)))

    def _take(fpath: str, lineno: int) -> int:
        nonlocal total_chars
        if (fpath, lineno) in seen_pts or fpath not in file_lines:
            return 0
        lines = file_lines[fpath]
        if not (1 <= lineno <= len(lines)):
            return 0
        if fpath not in chosen and len(chosen) >= max(1, min(max_snippets, MAX_COLD_SNIPPETS)):
            return 0
        rendered = f"{lineno:4d}: {lines[lineno - 1]}"
        extra = len(rendered) + (1 if chosen.get(fpath) else 0)
        if used_chars.get(fpath, 0) + extra > max_chars:
            return 0
        if total_chars + extra > total_budget:
            return 0
        seen_pts.add((fpath, lineno))
        chosen.setdefault(fpath, {})[lineno] = rendered
        used_chars[fpath] = used_chars.get(fpath, 0) + extra
        total_chars += extra
        return extra

    # Phase 1: protect all endpoint seeds before spending space on surrounding lines.
    for fpath, lineno in seeds:
        _take(fpath, lineno)

    # Phase 2: fair water-fill around seeds with ascending output order per file.
    streams = [_expand_around_line(file_lines, fpath, lineno) for fpath, lineno in seeds if fpath in chosen]
    spend = [0] * len(streams)
    active = list(range(len(streams)))
    while active and total_chars + 6 <= total_budget:
        k = min(active, key=spend.__getitem__)
        pt = next(streams[k], None)
        if pt is None:
            active.remove(k)
        else:
            spend[k] += _take(*pt)

    snippets: list[dict[str, str]] = []
    for fpath, rows in chosen.items():
        if not rows:
            continue
        label = f"{fpath} (focus L{focus})" if fpath == path else fpath
        snippets.append(
            {
                "label": label,
                "code": "\n".join(rows[ln] for ln in sorted(rows)),
            }
        )
    return snippets


def format_cold_triage_prompt(
    *,
    detector: str,
    symbol: str,
    path: str,
    start_line: int,
    confidence: str,
    evidence: str,
    snippets: Iterable[Mapping[str, Any]] = (),
    repository: str = "",
) -> str:
    """Format a strictly bounded prompt (`<= 12` snippets, `<= 3200` chars each, `<= 18000` chars total)."""
    parts = [
        f"Repository: {repository or '(local)'}",
        f"Finding: [{detector}] confidence={confidence} symbol={symbol} location={path}:{start_line}",
        f"Evidence: {evidence[:1200]}",
        "",
        "=== BOUNDED SOURCE SNIPPETS ===",
    ]
    used = sum(len(p) + 1 for p in parts)
    count = 0
    for snip in snippets:
        if count >= MAX_COLD_SNIPPETS:
            break
        label = str(snip.get("label") or snip.get("path") or f"snippet_{count + 1}")
        code = str(snip.get("code") or "")
        if len(code) > MAX_SNIPPET_CHARS:
            code = code[:MAX_SNIPPET_CHARS] + "\n... [snippet truncated]"
        block = f"--- {label} ---\n{code}"
        remaining = MAX_COLD_PROMPT_CHARS - used
        if remaining <= 120:
            break
        if len(block) > remaining:
            block = block[: remaining - 24] + "\n... [prompt capped]"
        parts.append(block)
        used += len(block) + 1
        count += 1
    if count == 0:
        parts.append("(no source snippets available — mark review_worthy)")
    return "\n".join(parts)[:MAX_COLD_PROMPT_CHARS]


def _validate_cold_structured(data: Any) -> tuple[str, str, str]:
    if not isinstance(data, dict):
        raise ReviewError(f"Expected JSON object from cold triage, got {type(data).__name__}")
    verdict = str(data.get("verdict") or "")
    if verdict not in _VERDICT_PRIORITY:
        raise ReviewError(f"Invalid cold triage verdict: {verdict!r}")
    hint = str(data.get("fp_root_cause_hint") or "").strip()
    if verdict != "suppress_false_alarm":
        hint = ""
    elif hint not in FP_ROOT_CAUSE_TAGS:
        hint = "other"
    reason = str(data.get("reason") or "").strip()
    if not reason:
        raise ReviewError("Cold triage response missing non-empty 'reason'")
    return verdict, hint, reason[:280]


def micro_triage_candidate(
    *,
    candidate_id: str,
    detector: str,
    symbol: str,
    path: str,
    start_line: int,
    confidence: str,
    evidence: str,
    snippets: Iterable[Mapping[str, Any]] = (),
    repository: str = "",
    model: str | None = None,
    timeout_s: float = 45.0,
    transport: Callable[[str, str, str], dict[str, Any]] | None = None,
) -> MicroTriageItem:
    """Evaluate one cold-audit candidate with a bounded Gemini or OpenAI/Codex micro-model call."""
    t0 = time.perf_counter()
    prompt = format_cold_triage_prompt(
        detector=detector,
        symbol=symbol,
        path=path,
        start_line=start_line,
        confidence=confidence,
        evidence=evidence,
        snippets=snippets,
        repository=repository,
    )
    chosen_model = model or os.environ.get("MIPDELTA_REVIEW_MODEL")
    if transport is not None:
        eff_model = chosen_model or DEFAULT_GEMINI_MODEL
        raw = transport(COLD_TRIAGE_SYSTEM_PROMPT, prompt, eff_model)
        backend = str(raw.get("_backend") or "transport")
        used_model = str(raw.get("_model") or eff_model)
        cost_raw = raw.get("_cost_usd")
        cost = round(float(cost_raw), 6) if isinstance(cost_raw, (int, float)) else None
        structured = raw
    else:
        backend_sel, api_key, eff_model = _select_provider(chosen_model)
        if backend_sel == "gemini_api":
            structured, backend, used_model, cost = _call_gemini_structured(
                prompt,
                system_prompt=COLD_TRIAGE_SYSTEM_PROMPT,
                gemini_schema=_COLD_TRIAGE_GEMINI_SCHEMA,
                api_key=api_key,
                model=eff_model,
                timeout_s=timeout_s,
            )
        else:
            structured, backend, used_model, cost = _call_openai_structured(
                prompt,
                system_prompt=COLD_TRIAGE_SYSTEM_PROMPT,
                schema_name="mipdelta_cold_triage",
                json_schema=COLD_TRIAGE_SCHEMA,
                api_key=api_key,
                model=eff_model,
                timeout_s=timeout_s,
            )
    verdict, hint, reason = _validate_cold_structured(structured)
    return MicroTriageItem(
        candidate_id=candidate_id,
        detector=detector,
        symbol=symbol,
        path=path,
        confidence=confidence,
        verdict=verdict,
        fp_root_cause_hint=hint,
        reason=reason,
        backend=backend,
        model=used_model,
        wall_ms=round((time.perf_counter() - t0) * 1000.0, 3),
        cost_usd=cost,
    )


def micro_triage_batch(
    candidates: Iterable[Mapping[str, Any]],
    *,
    model: str | None = None,
    timeout_s: float = 45.0,
    transport: Callable[[str, str, str], dict[str, Any]] | None = None,
) -> MicroTriageBatchResult:
    """Run bounded Stage-2 micro-triage across candidates, fail-open per item, prioritized by verdict."""
    items: list[MicroTriageItem] = []
    counts = {"confirm_omission": 0, "review_worthy": 0, "suppress_false_alarm": 0}
    total_cost = 0.0
    t_batch = time.perf_counter()
    for cand in candidates:
        cid = str(cand.get("candidate_id") or "")
        detector = str(cand.get("detector") or "unknown")
        symbol = str(cand.get("symbol") or "")
        path = str(cand.get("path") or "")
        confidence = str(cand.get("confidence") or "candidate")
        start_line = int(cand.get("start_line") or 1)
        evidence = str(cand.get("evidence") or "")
        if isinstance(cand.get("evidence"), (list, tuple)):
            evidence = "; ".join(str(x) for x in cand["evidence"])
        snippets = cand.get("snippets") or ()
        repository = str(cand.get("repository") or "")
        t_item = time.perf_counter()
        try:
            item = micro_triage_candidate(
                candidate_id=cid,
                detector=detector,
                symbol=symbol,
                path=path,
                start_line=start_line,
                confidence=confidence,
                evidence=evidence,
                snippets=snippets,
                repository=repository,
                model=model,
                timeout_s=timeout_s,
                transport=transport,
            )
        except Exception as exc:  # noqa: BLE001 - fail-open per candidate
            item = MicroTriageItem(
                candidate_id=cid,
                detector=detector,
                symbol=symbol,
                path=path,
                confidence=confidence,
                verdict="review_worthy",
                fp_root_cause_hint="",
                reason=f"Micro-triage failed open; manual source review required ({str(exc)[:180]})",
                backend="error_fail_open",
                model=model or DEFAULT_GEMINI_MODEL,
                wall_ms=round((time.perf_counter() - t_item) * 1000.0, 3),
                cost_usd=None,
                error=str(exc)[:300],
            )
        items.append(item)
        counts[item.verdict] = counts.get(item.verdict, 0) + 1
        if item.cost_usd is not None:
            total_cost += item.cost_usd
    items.sort(
        key=lambda it: (
            _VERDICT_PRIORITY.get(it.verdict, 9),
            _CONFIDENCE_PRIORITY.get(it.confidence, 9),
            it.detector,
            it.candidate_id,
        )
    )
    return MicroTriageBatchResult(
        items=tuple(items),
        counts_by_verdict=counts,
        total_cost_usd=round(total_cost, 6),
        total_wall_ms=round((time.perf_counter() - t_batch) * 1000.0, 3),
    )

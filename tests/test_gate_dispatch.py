"""Regression tests for legitimate branch and container parameter forwarding patterns.

Exercises both diff (`analyze_delta`) and cold-snapshot (`audit_workspace`) modes
across conditional dict builders, positional arg lists, branch-selected callees,
branch-selected endpoints, branch-selected config entries, and a positive omission
control.
"""
from __future__ import annotations

from mipdelta import analyze_delta, audit_workspace


def _check(callees: str, original: str, changed: str) -> dict[str, list[tuple[str, str, int, list[str]]]]:
    before = {"pkg/client.py": callees + original}
    after = {"pkg/client.py": callees + changed}
    return {
        mode: [(f.detector, f.symbol, f.start_line, list(f.evidence)) for f in findings]
        for mode, findings in (("diff", analyze_delta(before, after)), ("cold", audit_workspace(after)))
    }


def test_conditional_keyword_bag():
    results = _check(
        "def transport(timeout=None): return timeout\n",
        "def wrap(): return transport()\n",
        """def wrap(timeout=None):
    opts = {}
    if timeout:
        opts["timeout"] = timeout
    return transport(**opts)
""",
    )
    assert results == {"diff": [], "cold": []}


def test_append_positional_args():
    results = _check(
        "def call(p=None): return p\n",
        "def wrap(): return call()\n",
        """def wrap(p=None):
    args = []
    args.append(p)
    return call(*args)
""",
    )
    assert results == {"diff": [], "cold": []}


def test_branch_picks_send():
    results = _check(
        "def send_v1(payload): return payload\n"
        "def send_v2(payload): return payload\n",
        "def wrap(payload): return send_v1(payload)\n",
        """def wrap(payload, use_v2=False):
    if use_v2:
        return send_v2(payload)
    return send_v1(payload)
""",
    )
    assert results == {"diff": [], "cold": []}


def test_endpoint_selected_by_branch():
    results = _check(
        "def send(url, verify=True, timeout=5.0, use_v2=False):\n"
        "    return (url, verify, timeout, use_v2)\n",
        "def wrap(url, timeout=5.0): return send(url, timeout=timeout)\n",
        """def wrap(url, verify=True, timeout=5.0, use_v2=False):
    if use_v2:
        endpoint = '/v2'
    else:
        endpoint = '/v1'
    return send(url + endpoint, verify=verify, timeout=timeout)
""",
    )
    assert results == {"diff": [], "cold": []}


def test_branch_selects_config_bag_entry():
    results = _check(
        "def send_cfg(url, cfg, timeout=5.0, retries=0, use_v2=False):\n"
        "    return (url, cfg, timeout, retries, use_v2)\n",
        "def wrap(url, cfg, timeout=5.0): return send_cfg(url, cfg, timeout=timeout)\n",
        """def wrap(url, timeout=5.0, retries=0, use_v2=False):
    kw = {}
    if use_v2:
        kw["mode"] = "v2"
    kw.setdefault("retries", retries)
    return send_cfg(url, kw, timeout=timeout)
""",
    )
    assert results == {"diff": [], "cold": []}


def test_real_omission_still_fires():
    results = _check(
        "def send(url, timeout=5.0): return (url, timeout)\n",
        "def wrap(url): return send(url)\n",
        "def wrap(url, timeout=5.0): return send(url)\n",
    )
    assert any(row[0] == "delegating_wrapper_review" for row in results["diff"]), results

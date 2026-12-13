"""Target #14 verification: Stage-2 lifecycle-shift rubric and multi-line deprecation parsing."""
from __future__ import annotations

import asyncio

from mipdelta.model import Finding
from mipdelta.review import REVIEW_SYSTEM_PROMPT, ReviewResult, review_findings
from mipdelta.solidity import audit_solidity_workspace


def test_target14_eager_vs_deferred_lifecycle_oracle():
    """Verify observable event-ordering difference between eager execution and deferred coroutine storage."""
    events: list[str] = []

    def eager_register() -> str:
        events.append("register:start")
        return "done"

    async def deferred_register() -> str:
        events.append("register:start")
        return "done"

    # Eager call fires immediately before batch dispatch.
    events.clear()
    res_eager = eager_register()
    events.append("batch:dispatched")
    assert res_eager == "done"
    assert events == ["register:start", "batch:dispatched"]

    # Deferred coroutine created without immediate await executes only at teardown.
    events.clear()
    coro = deferred_register()
    events.append("batch:dispatched")
    assert events == ["batch:dispatched"]
    asyncio.run(coro)
    assert events == ["batch:dispatched", "register:start"]


def test_target14_review_prompt_encodes_lifecycle_shift_rubric():
    assert "execution-timing-shifted" in REVIEW_SYSTEM_PROMPT
    assert "eager-to-deferred" in REVIEW_SYSTEM_PROMPT
    assert "deferred storage/teardown awaiting" in REVIEW_SYSTEM_PROMPT

    captured: dict[str, str] = {}

    def _mock_transport(prompt: str, model: str) -> ReviewResult:
        captured["prompt"] = prompt
        captured["model"] = model
        return ReviewResult(
            verdict="review_worthy",
            reason="start_requests changed from eager execution to deferred teardown awaiting.",
            backend="mock",
            model=model,
            wall_ms=1.0,
        )

    finding = Finding(
        detector="async_contract_review",
        symbol="Crawler.crawl",
        path="scrapy/crawler.py",
        start_line=12,
        end_line=12,
        evidence=("calls async start_requests without immediate await (deferred to teardown)",),
        confidence="high",
    )
    after_sources = {
        "scrapy/crawler.py": (
            "class Crawler:\n"
            "    async def start_requests(self):\n"
            "        return []\n"
            "    def crawl(self):\n"
            "        self._pending.append(self.start_requests())\n"
        )
    }
    res = review_findings(
        findings=[finding],
        anchor_for=lambda f: f.symbol,
        after_sources=after_sources,
        diff_text="+        self._pending.append(self.start_requests())\n",
        subject="Defer start_requests until engine teardown",
        transport=_mock_transport,
    )
    assert res.verdict == "review_worthy"
    assert "Crawler.crawl" in captured["prompt"]
    assert "scrapy/crawler.py" in captured["prompt"]


def test_target14_adjacent_deprecated_vs_active_declarations():
    """Multiline deprecation and // Unused comments suppress old slots without hiding active dead slots."""
    src = """
pragma solidity ^0.8.20;
contract Ledger {
    /*
       IMPORTANT: Deprecated in v2; kept for storage compatibility.
    */
    uint256 private _legacySlot;
    // Unused
    address private _oldOwner;
    // tracks unused balance in active vault
    uint256 private _activeUnusedBalance;
    function record(uint256 v) external {
        _activeUnusedBalance = v;
    }
}
"""
    hits = [f for f in audit_solidity_workspace({"src/Ledger.sol": src}) if f.detector == "state_sink_review"]
    symbols = {f.symbol for f in hits}
    assert "Ledger._legacySlot" not in symbols
    assert "Ledger._oldOwner" not in symbols
    assert "Ledger._activeUnusedBalance" in symbols

"""Advisory identifier tags, never proof of exploitability or reachability."""
from dataclasses import replace
import re
from typing import Iterable, Mapping
from .model import Finding

_WORDS = {
    'value': frozenset('transfer send mint burn redeem withdraw deposit borrow repay shares assets balance amount settle settlement'.split()),
    'authority': frozenset('authority signer owner admin program has_one seeds pause paused freeze frozen liquidation liquidate reentrancy nonreentrant'.split()),
    'accounting_boundary': frozenset('round rounding slippage nonce chainid chain_id deadline'.split()),
}


def tag_findings(findings: Iterable[Finding], masked_sources: Mapping[str, str]) -> list[Finding]:
    """Tag the reported line span of comment/string-masked source.

    Missing source yields only detector-family metadata. Hints never suppress
    findings or establish economic impact.
    """
    result = []
    for finding in findings:
        lines = masked_sources.get(finding.path, '').splitlines()
        text = '\n'.join(lines[max(0, finding.start_line - 1):finding.end_line])
        identifiers = re.findall(r'\b[A-Za-z_][A-Za-z0-9_]*\b', text)
        words = {word.lower() for word in identifiers}
        for identifier in identifiers:
            words.update(re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', identifier).lower().split('_'))
        tags = {name for name, terms in _WORDS.items() if words & terms}
        if 'sibling' in finding.detector or finding.detector.startswith('fork_'):
            tags.add('sibling_or_delta')
        result.append(replace(finding, value_surfaces=tuple(sorted(tags))))
    return result

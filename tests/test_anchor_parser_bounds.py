"""Regression for long masked test/comment regions in real Anchor source."""
import os
from pathlib import Path
import subprocess
import sys

from mipdelta.anchor import _find_impl_or_trait_spans, parse_anchor_file


def test_masked_whitespace_scan_finishes_in_bounded_process():
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).parents[1] / 'src'))
    code = '''
from mipdelta.anchor import _find_impl_or_trait_spans
text = (' ' * 100 + chr(10)) * 3000 + 'fn free() {}' + chr(10) + 'impl Vault { fn guard(&self) {} }'
spans = _find_impl_or_trait_spans(text)
assert len(spans) == 1
assert text[spans[0][0]:spans[0][1]+1] == '{ fn guard(&self) {} }'
'''
    result = subprocess.run([sys.executable, '-c', code], env=env,
                            capture_output=True, timeout=3)
    assert result.returncode == 0, result.stderr


def test_item_scan_preserves_methods_and_does_not_swallow_return_impl():
    source = '''
pub(crate) unsafe trait Gate { fn blocked(&self); }
impl Gate for Vault { fn blocked(&self) {} }
pub fn helper() -> impl Iterator<Item=u8> { values() }
pub fn free_guard() { require!(true, Error::Guard); }
'''
    assert len(_find_impl_or_trait_spans(source)) == 2
    facts = parse_anchor_file('programs/app/src/lib.rs', source)
    assert 'blocked' not in facts.free_fns
    assert set(facts.free_fns) == {'helper', 'free_guard'}

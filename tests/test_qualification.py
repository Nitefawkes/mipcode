from hashlib import sha256

from mipdelta.qualification import EvidenceState, ReceiptAttachment, qualify
from mipdelta.model import Finding


def test_static_evidence_never_promotes_to_verified_execution():
    row = Finding('sibling_guard_asymmetry', 'withdraw', 'x.sol', 1, 2, 'high', (),
                  value_surfaces=('value', 'sibling_or_delta'))
    review = dict(actor='user', permissions='ordinary', sequence='withdraw twice',
                  impact='double payment', counterargument='intended retry',
                  counterargument_resolution='unresolved', policy_pin='policy1', source_pin='source1')
    result = qualify(row, review)
    assert result.state is EvidenceState.HYPOTHESIS
    assert not result.ready_for_execution
    assert 'counterargument_unresolved' in result.holds
    review['counterargument_resolution'] = 'tested against intended semantics'
    assert qualify(row, review).ready_for_execution
    assert qualify(row, review).state is EvidenceState.HYPOTHESIS


def test_missing_relevance_and_review_are_holds_not_false_positives():
    row = Finding('state_sink_review', 'unused', 'x.sol', 1, 2, 'high', ())
    result = qualify(row, {})
    assert result.state is EvidenceState.HYPOTHESIS
    assert 'value_or_authority_unestablished' in result.holds
    assert not result.ready_for_execution


def test_receipt_attachment_checks_integrity_and_pin_without_promotion():
    row = Finding('sibling_guard_asymmetry', 'withdraw', 'x.sol', 1, 2, 'high', ())
    data = b'local test transcript'
    digest = sha256(data).hexdigest()
    result = qualify(row, {'source_pin': 'pin'}, receipt=ReceiptAttachment('pin', digest, data))
    assert result.receipt_digest == digest
    assert result.state is EvidenceState.HYPOTHESIS
    result = qualify(row, {'source_pin': 'pin'}, receipt=ReceiptAttachment('pin', digest, b'edited'))
    assert result.receipt_digest is None
    assert 'receipt_integrity_failed' in result.holds
    result = qualify(row, {'source_pin': 'pin'}, receipt=ReceiptAttachment('wrong-pin', digest, data))
    assert 'receipt_source_pin_mismatch' in result.holds

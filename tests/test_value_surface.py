from mipdelta.model import Finding
from mipdelta.value_surface import tag_findings


def finding():
    return Finding('sibling_guard_asymmetry', 'Vault.withdraw', 'vault.sol', 1, 3,
                   'high', ('sibling differs',))


def test_tags_use_masked_site_not_comments_or_other_functions():
    row = tag_findings([finding()], {'vault.sol': 'function withdraw(uint shares) {\n require(!paused);\n burn(shares); }\nfunction other(){chainId();}'})[0]
    assert row.value_surfaces == ('authority', 'sibling_or_delta', 'value')
    row = tag_findings([finding()], {'vault.sol': '\n\n\nwithdraw mint burn'})[0]
    assert row.value_surfaces == ('sibling_or_delta',)


def test_tagging_preserves_original_finding_and_empty_source_is_unknown():
    original = finding()
    row = tag_findings([original], {})[0]
    assert original.value_surfaces == ()
    assert row.value_surfaces == ('sibling_or_delta',)
    assert row.evidence == original.evidence

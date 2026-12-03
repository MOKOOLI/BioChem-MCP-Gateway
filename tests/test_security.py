from app.core.security import api_key_matches, is_valid_exhaustiveness, is_valid_pdb_id


def test_api_key_comparison_requires_exact_nonempty_secret():
    assert api_key_matches("secret-value", "secret-value")
    assert not api_key_matches("wrong-value", "secret-value")
    assert not api_key_matches("", "secret-value")
    assert not api_key_matches("secret-value", "")


def test_pdb_accession_validation_rejects_path_and_url_injection():
    assert is_valid_pdb_id("4i22")
    assert is_valid_pdb_id("1ABC")
    assert not is_valid_pdb_id("../x")
    assert not is_valid_pdb_id("https://example.com")
    assert not is_valid_pdb_id("abcd")
    assert not is_valid_pdb_id("")


def test_docking_exhaustiveness_is_bounded_and_boolean_is_rejected():
    assert is_valid_exhaustiveness(1)
    assert is_valid_exhaustiveness(8)
    assert is_valid_exhaustiveness(32)
    assert not is_valid_exhaustiveness(0)
    assert not is_valid_exhaustiveness(33)
    assert not is_valid_exhaustiveness(True)
    assert not is_valid_exhaustiveness(8.5)

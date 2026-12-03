from app.core.security import (
    api_key_matches,
    is_valid_exhaustiveness,
    is_valid_pdb_id,
    parse_tenant_api_keys,
    resolve_api_principal,
    task_owner_key,
)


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


def test_tenant_api_keys_require_valid_ids_and_strong_secrets():
    keys = {"research-lab": "a" * 40, "pharma_01": "b" * 48}
    parsed = parse_tenant_api_keys(__import__("json").dumps(keys))
    assert parsed == keys
    assert parse_tenant_api_keys("") == {}
    for invalid in (
        '{"../admin":"' + "x" * 40 + '"}',
        '{"lab":"short"}',
        '["not-an-object"]',
        'not-json',
    ):
        try:
            parse_tenant_api_keys(invalid)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid tenant key configuration was accepted")


def test_api_key_resolves_to_tenant_and_disables_legacy_fallback_when_tenants_exist():
    tenant_keys = {"lab-a": "a" * 40, "lab-b": "b" * 40}
    assert resolve_api_principal("a" * 40, tenant_keys, "legacy-secret") == "lab-a"
    assert resolve_api_principal("b" * 40, tenant_keys, "legacy-secret") == "lab-b"
    assert resolve_api_principal("legacy-secret", tenant_keys, "legacy-secret") is None
    assert resolve_api_principal("wrong", tenant_keys, "legacy-secret") is None
    assert resolve_api_principal("legacy-secret", {}, "legacy-secret") == "_legacy_shared"


def test_task_owner_keys_are_namespaced():
    assert task_owner_key("task-123") == "biochem:task-owner:task-123"

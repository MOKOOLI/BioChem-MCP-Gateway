from app.core.security import (
    api_key_matches,
    is_valid_exhaustiveness,
    is_valid_pdb_id,
    parse_tenant_api_keys,
    resolve_api_principal,
    task_owner_key,
    parse_tenant_daily_quotas,
    tenant_daily_usage_key,
    tenant_active_jobs_key,
    tenant_daily_metrics_key,
    parse_tenant_nonnegative_ints,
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



def test_tenant_daily_quotas_validate_limits_and_tenant_ids():
    import json

    assert parse_tenant_daily_quotas(json.dumps({"lab-a": 10, "pharma_1": 100})) == {
        "lab-a": 10,
        "pharma_1": 100,
    }
    assert parse_tenant_daily_quotas("") == {}
    for invalid in (
        '{"../admin": 10}',
        '{"lab": 0}',
        '{"lab": -1}',
        '{"lab": true}',
        '[10]',
        'invalid-json',
    ):
        try:
            parse_tenant_daily_quotas(invalid)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid daily quota configuration was accepted")


def test_tenant_usage_counter_is_namespaced_by_tenant_and_day():
    assert tenant_daily_usage_key("lab-a", "2026-12-03") == (
        "biochem:usage:daily-jobs:lab-a:2026-12-03"
    )
    assert tenant_daily_usage_key("lab-a", "2026-12-03") != tenant_daily_usage_key(
        "lab-b", "2026-12-03"
    )



def test_tenant_compute_pricing_rejects_negative_or_invalid_values():
    import json

    assert parse_tenant_nonnegative_ints(
        json.dumps({"lab-a": 0, "pharma": 125}), "TEST_RATES"
    ) == {"lab-a": 0, "pharma": 125}
    for invalid in (
        '{"lab": -1}',
        '{"lab": true}',
        '[10]',
        'invalid-json',
        '{"../tenant": 10}',
    ):
        try:
            parse_tenant_nonnegative_ints(invalid, "TEST_RATES")
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid tenant pricing configuration was accepted")


def test_tenant_compute_metrics_and_active_job_keys_are_isolated():
    assert tenant_active_jobs_key("lab-a") != tenant_active_jobs_key("lab-b")
    assert tenant_daily_metrics_key("lab-a", "2026-12-03") == (
        "biochem:usage:metrics:lab-a:2026-12-03"
    )


def test_api_access_policy_fails_closed_in_production_without_credentials():
    from app.core.security import api_access_decision

    assert api_access_decision(None, "", "", "production") == ("not_configured", None)
    assert api_access_decision(None, "", "", "development") == ("allow_unconfigured", None)


def test_api_access_policy_rejects_invalid_tenant_configuration():
    from app.core.security import api_access_decision

    assert api_access_decision("x" * 40, "not-json", "", "production") == (
        "invalid_config",
        None,
    )


def test_api_access_policy_requires_valid_key_and_resolves_tenant():
    from app.core.security import api_access_decision

    tenant_keys = '{"lab-a":"' + "a" * 40 + '"}'
    assert api_access_decision(None, tenant_keys, "", "production") == (
        "unauthorized",
        None,
    )
    assert api_access_decision("wrong", tenant_keys, "", "production") == (
        "unauthorized",
        None,
    )
    assert api_access_decision("a" * 40, tenant_keys, "", "production") == (
        "authenticated",
        "lab-a",
    )


def test_api_access_policy_disables_legacy_key_fallback_with_tenant_keys():
    from app.core.security import api_access_decision

    tenant_keys = '{"lab-a":"' + "a" * 40 + '"}'
    assert api_access_decision("legacy-secret", tenant_keys, "legacy-secret", "production") == (
        "unauthorized",
        None,
    )
    assert api_access_decision("legacy-secret", "", "legacy-secret", "production") == (
        "authenticated",
        "_legacy_shared",
    )

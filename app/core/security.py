"""Small security primitives shared by the API and tests."""
import hmac
import json
import re


_PDB_ID_PATTERN = re.compile(r"^[0-9][A-Za-z0-9]{3}$")


def api_key_matches(candidate: str | None, configured_key: str) -> bool:
    """Compare API keys without leaking comparison timing."""
    if not candidate or not configured_key:
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), configured_key.encode("utf-8"))


_TENANT_ID_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")


def parse_tenant_api_keys(raw: str) -> dict[str, str]:
    """Parse tenant secrets from JSON without accepting ambiguous identities."""
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("TENANT_API_KEYS must be a JSON object") from exc
    if not isinstance(value, dict) or not value:
        raise ValueError("TENANT_API_KEYS must be a non-empty JSON object")
    parsed: dict[str, str] = {}
    for tenant_id, secret in value.items():
        if not isinstance(tenant_id, str) or not _TENANT_ID_PATTERN.fullmatch(tenant_id):
            raise ValueError("TENANT_API_KEYS contains an invalid tenant identifier")
        if not isinstance(secret, str) or len(secret) < 32:
            raise ValueError("Each tenant API key must contain at least 32 characters")
        parsed[tenant_id] = secret
    return parsed


def resolve_api_principal(candidate: str | None, tenant_keys: dict[str, str], legacy_key: str) -> str | None:
    """Resolve an API key to a tenant ID, or to the legacy shared principal."""
    if not candidate:
        return None
    for tenant_id, secret in tenant_keys.items():
        if api_key_matches(candidate, secret):
            return tenant_id
    if not tenant_keys and api_key_matches(candidate, legacy_key):
        return "_legacy_shared"
    return None


def parse_tenant_daily_quotas(raw: str) -> dict[str, int]:
    """Parse optional per-tenant daily job caps from JSON."""
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("TENANT_DAILY_JOB_QUOTAS must be a JSON object") from exc
    if not isinstance(value, dict):
        raise ValueError("TENANT_DAILY_JOB_QUOTAS must be a JSON object")
    parsed: dict[str, int] = {}
    for tenant_id, limit in value.items():
        if not isinstance(tenant_id, str) or not _TENANT_ID_PATTERN.fullmatch(tenant_id):
            raise ValueError("TENANT_DAILY_JOB_QUOTAS contains an invalid tenant identifier")
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            raise ValueError("Daily job quotas must be positive integers")
        parsed[tenant_id] = limit
    return parsed


def parse_tenant_nonnegative_ints(raw: str, setting_name: str) -> dict[str, int]:
    """Parse tenant-specific non-negative integer settings."""
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{setting_name} must be a JSON object") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{setting_name} must be a JSON object")
    parsed: dict[str, int] = {}
    for tenant_id, limit in value.items():
        if not isinstance(tenant_id, str) or not _TENANT_ID_PATTERN.fullmatch(tenant_id):
            raise ValueError(f"{setting_name} contains an invalid tenant identifier")
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
            raise ValueError(f"{setting_name} values must be non-negative integers")
        parsed[tenant_id] = limit
    return parsed


def tenant_active_jobs_key(tenant_id: str) -> str:
    return f"biochem:active-jobs:{tenant_id}"


def tenant_daily_metrics_key(tenant_id: str, day: str) -> str:
    return f"biochem:usage:metrics:{tenant_id}:{day}"


def tenant_daily_usage_key(tenant_id: str, day: str) -> str:
    """Return the Redis counter key for one tenant and UTC day."""
    return f"biochem:usage:daily-jobs:{tenant_id}:{day}"


def task_owner_key(task_id: str) -> str:
    """Namespace ownership metadata separately from Celery result records."""
    return f"biochem:task-owner:{task_id}"


def is_valid_pdb_id(value: str) -> bool:
    """Accept the four-character PDB accession format only."""
    return bool(_PDB_ID_PATTERN.fullmatch(value or ""))


def is_valid_exhaustiveness(value: int) -> bool:
    """Keep docking resource use within a documented bounded range."""
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 32


def api_access_decision(
    candidate: str | None,
    raw_tenant_keys: str,
    legacy_key: str,
    app_env: str,
) -> tuple[str, str | None]:
    """Return an explicit API access decision and authenticated principal.

    Decisions are: authenticated, unauthorized, invalid_config,
    not_configured, or allow_unconfigured (development only).
    """
    try:
        tenant_keys = parse_tenant_api_keys(raw_tenant_keys)
    except ValueError:
        return "invalid_config", None

    if not tenant_keys and not legacy_key:
        if app_env == "production":
            return "not_configured", None
        return "allow_unconfigured", None

    principal = resolve_api_principal(candidate, tenant_keys, legacy_key)
    if principal is None:
        return "unauthorized", None
    return "authenticated", principal

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.core.api_auth import require_api_key


def build_test_app(*, tenant_api_keys="", api_key="", app_env="production"):
    app = FastAPI()

    @app.middleware("http")
    async def api_key_middleware(request: Request, call_next):
        return await require_api_key(
            request,
            call_next,
            tenant_api_keys=tenant_api_keys,
            api_key=api_key,
            app_env=app_env,
        )

    @app.get("/api/private")
    async def private(request: Request):
        return {"tenant_id": getattr(request.state, "tenant_id", None)}

    @app.get("/health")
    async def health():
        return {"ok": True}

    return app


def test_http_api_rejects_missing_and_invalid_keys_in_production():
    client = TestClient(build_test_app())
    missing = client.get("/api/private")
    invalid = client.get("/api/private", headers={"X-API-Key": "wrong"})

    assert missing.status_code == 503
    assert missing.json()["detail"] == "API access is not configured"
    assert invalid.status_code == 503


def test_http_api_rejects_wrong_key_and_advertises_auth_scheme():
    client = TestClient(build_test_app(api_key="s" * 40))
    response = client.get("/api/private", headers={"X-API-Key": "wrong"})

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "ApiKey"


def test_http_api_sets_authenticated_tenant_context():
    secret = "a" * 40
    client = TestClient(
        build_test_app(tenant_api_keys='{"lab-a":"' + secret + '"}')
    )
    response = client.get("/api/private", headers={"X-API-Key": secret})

    assert response.status_code == 200
    assert response.json() == {"tenant_id": "lab-a"}


def test_http_api_disables_legacy_fallback_when_tenant_keys_are_configured():
    secret = "a" * 40
    client = TestClient(
        build_test_app(
            tenant_api_keys='{"lab-a":"' + secret + '"}',
            api_key="legacy-shared-secret",
        )
    )
    response = client.get("/api/private", headers={"X-API-Key": "legacy-shared-secret"})

    assert response.status_code == 401


def test_health_probe_remains_public_and_development_can_be_unconfigured():
    client = TestClient(build_test_app(app_env="development"))
    assert client.get("/health").status_code == 200
    response = client.get("/api/private")

    assert response.status_code == 200
    assert response.json() == {"tenant_id": None}


def test_http_api_fails_closed_on_invalid_tenant_configuration():
    client = TestClient(build_test_app(tenant_api_keys="not-json", api_key=""))
    response = client.get("/api/private", headers={"X-API-Key": "a" * 40})

    assert response.status_code == 503
    assert response.json()["detail"] == "API access configuration is invalid"

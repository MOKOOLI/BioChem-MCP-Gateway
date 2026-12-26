"""Exercise the API-key middleware through real ASGI HTTP requests."""
import json

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.core.api_auth import require_api_key


def build_test_app(*, tenant_keys: str = "", api_key: str = "", app_env: str = "production"):
    app = FastAPI()

    @app.middleware("http")
    async def api_key_guard(request: Request, call_next):
        return await require_api_key(
            request,
            call_next,
            tenant_api_keys=tenant_keys,
            api_key=api_key,
            app_env=app_env,
        )

    @app.get("/api/probe")
    async def protected_probe(request: Request):
        return {"tenant_id": getattr(request.state, "tenant_id", None)}

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    return app


def test_http_api_rejects_missing_key_in_production():
    client = TestClient(build_test_app())
    response = client.get("/api/probe")
    assert response.status_code == 503
    assert response.json() == {"detail": "API access is not configured"}


def test_http_api_rejects_missing_and_invalid_keys():
    key = "a" * 40
    client = TestClient(build_test_app(tenant_keys=json.dumps({"lab-a": key})))

    missing = client.get("/api/probe")
    invalid = client.get("/api/probe", headers={"X-API-Key": "wrong"})
    assert missing.status_code == 401
    assert invalid.status_code == 401
    assert missing.headers["www-authenticate"] == "ApiKey"
    assert invalid.json() == {"detail": "Valid X-API-Key header required"}


def test_http_api_authenticates_and_attaches_tenant_identity():
    key = "b" * 40
    client = TestClient(build_test_app(tenant_keys=json.dumps({"research-lab": key})))

    response = client.get("/api/probe", headers={"X-API-Key": key})

    assert response.status_code == 200
    assert response.json() == {"tenant_id": "research-lab"}


def test_http_api_rejects_invalid_tenant_key_configuration():
    client = TestClient(build_test_app(tenant_keys="not-json"))

    response = client.get("/api/probe", headers={"X-API-Key": "x" * 40})

    assert response.status_code == 503
    assert response.json() == {"detail": "API access configuration is invalid"}


def test_http_api_keeps_development_without_credentials_usable():
    client = TestClient(build_test_app(app_env="development"))

    response = client.get("/api/probe")

    assert response.status_code == 200
    assert response.json() == {"tenant_id": None}


def test_http_health_route_remains_public_in_production():
    client = TestClient(build_test_app())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

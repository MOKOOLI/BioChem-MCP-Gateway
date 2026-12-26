"""HTTP API-key middleware shared by the application and integration tests."""
from fastapi import Request
from fastapi.responses import JSONResponse

from app.core.security import api_access_decision


async def require_api_key(request: Request, call_next, *, tenant_api_keys: str, api_key: str, app_env: str):
    """Protect /api routes while leaving health probes and non-API paths public."""
    if request.url.path.startswith("/api/"):
        decision, principal = api_access_decision(
            request.headers.get("X-API-Key"),
            tenant_api_keys,
            api_key,
            app_env,
        )
        if decision == "invalid_config":
            return JSONResponse(status_code=503, content={"detail": "API access configuration is invalid"})
        if decision == "not_configured":
            return JSONResponse(status_code=503, content={"detail": "API access is not configured"})
        if decision == "unauthorized":
            return JSONResponse(
                status_code=401,
                content={"detail": "Valid X-API-Key header required"},
                headers={"WWW-Authenticate": "ApiKey"},
            )
        if decision == "authenticated":
            request.state.tenant_id = principal
    return await call_next(request)

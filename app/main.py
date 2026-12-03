from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from loguru import logger

from app.api.router import api_router
from app.core.config import settings
from app.core.security import parse_tenant_api_keys, resolve_api_principal

app = FastAPI(
    title=settings.APP_NAME,
    version="0.2.0",
    debug=settings.DEBUG,
    docs_url="/docs" if settings.APP_ENV != "production" else None,
    redoc_url="/redoc" if settings.APP_ENV != "production" else None,
    openapi_url="/openapi.json" if settings.APP_ENV != "production" else None,
)
app.include_router(api_router)


@app.middleware("http")
async def require_api_key(request: Request, call_next):
    """Protect /api routes; leave platform health probes public."""
    if request.url.path.startswith("/api/"):
        try:
            tenant_keys = parse_tenant_api_keys(settings.TENANT_API_KEYS)
        except ValueError:
            logger.exception("Tenant API key configuration is invalid")
            return JSONResponse(status_code=503, content={"detail": "API access configuration is invalid"})
        if not tenant_keys and not settings.API_KEY:
            if settings.APP_ENV == "production":
                return JSONResponse(status_code=503, content={"detail": "API access is not configured"})
        else:
            principal = resolve_api_principal(
                request.headers.get("X-API-Key"), tenant_keys, settings.API_KEY
            )
            if principal is None:
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Valid X-API-Key header required"},
                    headers={"WWW-Authenticate": "ApiKey"},
                )
            request.state.tenant_id = principal
    return await call_next(request)


@app.on_event("startup")
async def startup_event():
    if settings.APP_ENV == "production":
        try:
            tenant_keys = parse_tenant_api_keys(settings.TENANT_API_KEYS)
        except ValueError as exc:
            raise RuntimeError("TENANT_API_KEYS configuration is invalid") from exc
        if not tenant_keys and not settings.API_KEY:
            raise RuntimeError("TENANT_API_KEYS or API_KEY must be configured in production")
    logger.info("{} starting in {} mode", settings.APP_NAME, settings.APP_ENV)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host=settings.HOST, port=settings.PORT, reload=settings.DEBUG)

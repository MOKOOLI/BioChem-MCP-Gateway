from fastapi import FastAPI, Request
from loguru import logger

from app.api.router import api_router
from app.core.config import settings
from app.core.api_auth import require_api_key
from app.core.security import parse_tenant_api_keys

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
async def api_key_middleware(request: Request, call_next):
    """Protect API routes through the shared, independently testable middleware."""
    return await require_api_key(
        request,
        call_next,
        tenant_api_keys=settings.TENANT_API_KEYS,
        api_key=settings.API_KEY,
        app_env=settings.APP_ENV,
    )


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

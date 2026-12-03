from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # App
    APP_NAME: str = "BioChem MCP Gateway"
    APP_ENV: str = "development"
    DEBUG: bool = False
    HOST: str = "0.0.0.0"
    PORT: int = 8000

    # API access. A single shared key is an initial deployment guard, not
    # a substitute for per-user/per-tenant API keys and authorization.
    API_KEY: str = ""
    # JSON object mapping tenant IDs to individual API secrets, e.g. {"lab-a":"..."}.
    # Prefer this over the legacy shared API_KEY for multi-customer deployments.
    TENANT_API_KEYS: str = ""
    JOB_OWNERSHIP_TTL_SECONDS: int = 604800
    DEFAULT_DAILY_JOB_QUOTA: int = 25
    TENANT_DAILY_JOB_QUOTAS: str = ""
    DEFAULT_MAX_CONCURRENT_JOBS: int = 2
    TENANT_CONCURRENT_JOB_LIMITS: str = ""
    DEFAULT_COMPUTE_PRICE_PER_MINUTE_CENTS: int = 0
    TENANT_COMPUTE_PRICE_PER_MINUTE_CENTS: str = ""

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"

    # External APIs
    RHEA_BASE_URL: str = "https://www.rhea-db.org/rhea"
    CHEBI_BASE_URL: str = "https://www.ebi.ac.uk/ols4/api"
    UNIPROT_BASE_URL: str = "https://rest.uniprot.org"
    ALPHAFOLD_BASE_URL: str = "https://alphafold.ebi.ac.uk/files"

    # Cache
    CACHE_TTL_SEMANTIC: int = 3600
    CACHE_TTL_RESULT: int = 86400
    CACHE_TTL_STRUCTURE: int = 604800

    # Paths
    DATA_DIR: str = "./data"
    STRUCTURE_DIR: str = "./data/structures"
    DOCKING_DIR: str = "./data/docking"

    # Observability
    OTEL_SERVICE_NAME: str = "biochem-mcp-gateway"
    JAEGER_ENDPOINT: str = "http://localhost:14268/api/traces"
    LANGFUSE_PUBLIC_KEY: str = ""
    LANGFUSE_SECRET_KEY: str = ""


settings = Settings()

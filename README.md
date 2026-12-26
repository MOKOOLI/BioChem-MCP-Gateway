# 🧬 BioChem MCP Gateway

[![M8ven Verified](https://m8ven.ai/badge/mcp/mokooli/biochem-mcp-gateway?variant=verified)](https://m8ven.ai/mcp/mokooli/biochem-mcp-gateway?s=readme&mp=tqlz40.l4G8wLhJSunxaM4uzpeBKU)

A full-stack platform connecting biochemical databases (Rhea, ChEBI, UniProt, PDBe) to AI agents via the Model Context Protocol (MCP), with molecular docking capabilities.

## Features
- **Biochemical databases:** Rhea, ChEBI, UniProt and PDBe.
- **Cheminformatics:** RDKit-based descriptors and similarity utilities.
- **Molecular docking:** asynchronous AutoDock Vina jobs through Celery.
- **MCP server:** six tools exposed to trusted MCP clients.
- **REST API:** FastAPI endpoints and server-sent events (SSE).
- **Deployment:** Docker Compose.

## Tech stack
Python 3.11, FastAPI, Celery, Redis, RDKit, Meeko, AutoDock Vina and Docker Compose.

## Quick start (local Docker Compose)

From the repository root:

```bash
cp docker/.env.example docker/.env
# Edit docker/.env and set either API_KEY or TENANT_API_KEYS.
docker compose -f docker/docker-compose.yml --env-file docker/.env up -d --build
```

The API listens on `http://localhost:8000`. Production mode disables interactive API documentation routes. Redis is reachable only on the Compose network; its port is not published to the host by the sample Compose file.

## REST API authentication

All `/api/` routes require the `X-API-Key` header. Health probes are public. Production fails closed when API authentication is missing or its configuration is invalid. API documentation routes are disabled in production. Molecular inputs are bounded and validated, and sensitive molecular inputs are not written to application logs.

### Single shared deployment key

For a single trusted deployment, set a long random `API_KEY` in `docker/.env` and send it as `X-API-Key`:

```bash
curl -H "X-API-Key: $API_KEY" "http://localhost:8000/api/rhea/search?q=glucose"
```

This mode treats every authenticated caller as the same principal (`_legacy_shared`). It is not suitable for isolating unrelated customers from one another.

### Tenant API keys

For a multi-organization deployment, configure `TENANT_API_KEYS` as a JSON object mapping stable tenant IDs to unique random secrets of at least 32 characters:

```bash
TENANT_API_KEYS='{"university-lab":"REPLACE_WITH_A_LONG_RANDOM_SECRET","pharma-rnd":"REPLACE_WITH_A_DIFFERENT_LONG_RANDOM_SECRET"}'
```

When `TENANT_API_KEYS` is configured, tenant keys are used for authentication and the legacy shared `API_KEY` is not accepted as a fallback. Tenant keys must be generated and managed outside the application; do not commit real secrets to Git. Key issuance, rotation automation, self-service organization management and a database-backed audit trail are not provided.

Docking submission stores the authenticated tenant as task owner in Redis before enqueueing. Status polling and SSE streaming check ownership; unknown, expired and cross-tenant task IDs return the same 404 response. Ownership metadata expires after `JOB_OWNERSHIP_TTL_SECONDS` (604800 seconds / seven days by default).

## Docking quotas and usage

Redis is required for docking submission, ownership checks, quotas and usage metrics. If ownership cannot be checked, the API fails closed.

### Daily submission quota

The default is 25 submitted jobs per tenant per UTC day. Configure the default or tenant-specific overrides:

```bash
DEFAULT_DAILY_JOB_QUOTA=25
TENANT_DAILY_JOB_QUOTAS='{"university-lab":50,"pharma-rnd":250}'
```

Over-quota submissions return HTTP 429 with usage and reset information. An authenticated tenant can read its own usage from `GET /api/docking/usage/daily`. Redis Lua scripts make reservations atomic; failed queue submissions roll back reservations where Redis remains available.

### Concurrent jobs

The default is two queued-or-running jobs per tenant:

```bash
DEFAULT_MAX_CONCURRENT_JOBS=2
TENANT_CONCURRENT_JOB_LIMITS='{"university-lab":3,"pharma-rnd":8}'
```

Reservations use Redis sorted sets and expire after 48 hours as a recovery bound if a worker is terminated before cleanup. Investigate prolonged queue outages before relying on the displayed active-job count.

### Usage metering and estimate-only pricing

Workers record wall-clock execution seconds and completed/failed job counts per tenant and UTC day. Metrics are retained in Redis for 90 days. Optional estimate rates are configured in integer US cents per minute:

```bash
DEFAULT_COMPUTE_PRICE_PER_MINUTE_CENTS=0
TENANT_COMPUTE_PRICE_PER_MINUTE_CENTS='{"university-lab":15,"pharma-rnd":30}'
```

The usage endpoint reports active jobs, limits, compute seconds, rounded-up billable minutes, completed/failed jobs and estimated cost in cents. This is an estimate based on wall-clock worker time, not CPU/GPU utilization, a contractual price, invoice or payment. There is no billing ledger or payment processing.

Redis is the current operational source of truth. Metrics are not archived to a durable analytics database, and hard-killed workers may not complete final usage accounting. The 48-hour concurrency lease provides a recovery bound, not proof that a job completed.

## Operational and security boundaries

- Keep Redis and Celery broker/result services on a private network. The sample Compose file does not publish Redis to the host.
- Use unique tenant secrets, protect `docker/.env`, and rotate credentials operationally if exposed.
- The tenant-key feature is environment-managed; it is not a full customer identity or organization-management product.
- The MCP stdio server is intended for a trusted local runtime and does not provide remote MCP authentication.
- No invoice, payment, or live customer billing is performed.
- CI tests exercise authentication, Redis Lua quota/ownership paths and mocked worker lifecycle behavior. They do not constitute a live molecular-docking acceptance test against PDBe, Open Babel, Meeko or AutoDock Vina.

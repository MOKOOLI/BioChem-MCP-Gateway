# 🧬 BioChem MCP Gateway

A full-stack platform connecting biochemical databases (Rhea, ChEBI, UniProt, PDBe) to AI agents via the Model Context Protocol (MCP), with molecular docking capabilities.

## 🚀 Features
- **4 Biochemical Databases:** Rhea, ChEBI, UniProt, PDBe.
- **Cheminformatics:** RDKit (Lipinski, similarity).
- **Molecular Docking:** AutoDock Vina with async Celery tasks.
- **MCP Server:** 6 tools exposed to LLMs.
- **REST API:** FastAPI + SSE.
- **Fully Dockerized.**

## 🛠 Tech Stack
- Python 3.11, FastAPI, Celery, Redis
- RDKit, Meeko, AutoDock Vina
- Docker, Docker Compose

## 🚀 Quick Start

cd docker
cp .env.example .env  # edit .env and set a strong API_KEY
docker compose up -d

API Docs: http://localhost:8000/docs

## 🧪 Example Docking

curl -X POST "http://localhost:8000/api/docking/submit" -H "Content-Type: application/json" -d "{\"smiles\":\"COc1cc2ncnc(Nc3ccc(F)c(Cl)c3)c2cc1OCCCN1CCOCC1\",\"pdb_id\":\"4i22\",\"exhaustiveness\":8}"

## API security baseline

The REST API requires the `X-API-Key` header whenever `API_KEY` is configured. Production mode refuses to start without this secret; the health endpoints remain public for platform probes. API documentation routes are disabled in production. Molecular inputs are length-bounded, docking PDB accessions and exhaustiveness are validated, and submitted structures/search parameters are not written to application logs.

For Docker Compose, copy `docker/.env.example` to `docker/.env` and replace the placeholder with a long random secret before starting the stack. Send the key in the `X-API-Key` header:

```bash
curl -H "X-API-Key: $API_KEY" http://localhost:8000/api/rhea/search?q=glucose
```

**Important scope limitation:** this is a single shared deployment key for the initial hardening milestone. It is not yet per-user login, self-service organization management, usage metering, or per-customer billing. Tenant-key mode adds tenant-scoped ownership checks for docking jobs; the legacy shared-key mode intentionally treats all callers as one shared principal. Do not expose this shared-key deployment as a public multi-customer service until those controls, rate limits, and job quotas are implemented. The MCP stdio server is intended for a trusted local runtime and has no remote authentication layer.


## Tenant API keys and docking job isolation

For a multi-organization deployment, configure `TENANT_API_KEYS` as a JSON object whose keys are stable tenant IDs and whose values are unique random secrets of at least 32 characters. Example (replace these placeholders with independently generated secrets):

```bash
TENANT_API_KEYS='{"university-lab":"REPLACE_WITH_40_PLUS_RANDOM_CHARACTERS","pharma-rnd":"REPLACE_WITH_ANOTHER_40_PLUS_RANDOM_CHARACTERS"}'
```

When `TENANT_API_KEYS` is configured, tenant keys are used for API authentication and the legacy shared `API_KEY` is not accepted as a fallback. Docking submission writes the tenant owner to Redis before enqueueing the Celery task. Both status polling and SSE streaming verify that owner; unknown, expired, or cross-tenant task IDs return the same 404 response. Ownership metadata expires after `JOB_OWNERSHIP_TTL_SECONDS` (7 days by default), so task result retention should be aligned with that period.

This is an environment-managed tenant-key MVP, not a self-service organization/account system: key issuance, rotation workflows, billing, rate limits, per-tenant compute quotas, and database-backed audit history remain future work. Redis availability is required for docking submission and task access; the API fails closed if ownership metadata cannot be checked.


## Tenant quotas and usage metering

Docking submissions are metered per tenant using an atomic Redis counter scoped to the UTC calendar day. The default cap is 25 submitted jobs per tenant per UTC day. Set `DEFAULT_DAILY_JOB_QUOTA` to change the default, or provide per-tenant overrides through `TENANT_DAILY_JOB_QUOTAS`:

```bash
DEFAULT_DAILY_JOB_QUOTA=25
TENANT_DAILY_JOB_QUOTAS='{"university-lab":50,"pharma-rnd":250}'
```

A submission over the cap receives HTTP 429 with the configured limit, current usage, reset timestamp, and `Retry-After` header. The authenticated tenant can inspect its own usage at `GET /api/docking/usage/daily`; the response includes jobs submitted, daily limit, remaining allowance, and UTC reset time. Redis Lua makes quota reservation atomic under concurrent requests. If ownership registration or queue submission fails, the reserved count is rolled back.

This first meter counts submitted docking jobs, not CPU/GPU seconds, molecular complexity, or monetary cost. It is an operational usage quota, not billing. Redis is the source of truth; usage history is not yet archived to a durable analytics database.

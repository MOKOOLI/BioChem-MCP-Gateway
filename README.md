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

**Important scope limitation:** this is a single shared deployment key for the initial hardening milestone. It is not yet per-user authentication, per-tenant authorization, usage metering, or task ownership isolation. Do not expose this shared-key deployment as a public multi-customer service until those controls, rate limits, and job quotas are implemented. The MCP stdio server is intended for a trusted local runtime and has no remote authentication layer.

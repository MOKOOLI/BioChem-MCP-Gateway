# Security Self-Assessment: Scope and Evidence Matrix

**Target:** BioChem MCP Gateway  
**Assessment type:** Maintainer-led source and test inventory (not an independent audit)  
**Assessment date:** 2026-12-29  
**Reviewed ref:** main at the time of review  
**Status:** Preliminary source review completed for the files listed below; CI was not executed by this documentation change.

## Scope and limitations

Reviewed:
- `app/core/api_auth.py`
- `app/core/security.py`
- `app/api/routes/docking.py`
- `docker/docker-compose.yml`
- `tests/test_api_auth_http.py`
- `tests/test_api_auth_middleware.py`
- `tests/test_security.py`
- `tests/test_redis_quota_integration.py`
- `.github/workflows/security.yml`
- `.github/workflows/security-validation.yml`

Not reviewed:
- Every route, worker, dependency, and deployment environment.
- A live production deployment or third-party services.
- Cloud IAM, DNS, TLS termination, host firewall, backups, or secret-manager configuration.
- Formal cryptographic design or independent penetration testing.
- Smart contracts, blockchain consensus, wallets, bridges, or DeFi protocol logic.

This document is not a certification, comprehensive audit, penetration-test attestation, or guarantee of security.

## Source observations

- API middleware applies API-key decisions to paths beginning `/api/`; health and non-API paths bypass this middleware.
- Key comparison uses Python's `hmac.compare_digest`; tenant IDs are regex-constrained and tenant secrets must be at least 32 characters.
- When tenant keys exist, the legacy shared-key fallback is disabled. Production with no configured key fails closed.
- Docking requests bound SMILES input length to 1–4096 characters, constrain exhaustiveness to 1–32, and validate four-character PDB accession IDs.
- Task ownership metadata is written before Celery enqueueing. Status and SSE routes check ownership before reading/streaming task results; missing/foreign ownership returns 404, and Redis ownership-check errors return 503.
- Daily quota and concurrent-job reservations use Redis Lua scripts. Queue failure attempts to roll back owner metadata and counters.
- The Compose file does not publish Redis ports to the host, while the API port is published as `8000:8000`; the actual host firewall, reverse proxy, TLS, and network exposure still need deployment-level review.
- The documented MCP stdio server trust boundary is not equivalent to authenticated remote MCP access.

These are source observations, not proof that the whole application is secure.

## Existing test coverage found in the repository

The source tree contains tests for:
- Missing, invalid, valid and tenant API keys; development vs production behavior; public health route.
- Tenant-key parsing, key comparison, input validation, and access-policy decisions.
- Daily quota Lua reservations, concurrency caps, expired leases, tenant isolation, ownership checks, cross-tenant status/SSE denial, Redis failure, queue failure rollback, and quota rejection.

The repository includes a GitHub Actions workflow that provisions Redis and runs `pytest -q tests/`. The workflow configuration was inspected, but **no test run was triggered or observed for this documentation-only PR**. Do not describe these tests as passing until a run completes successfully.

## Follow-up verification matrix

| Control area | Source/test evidence found | Remaining verification |
|---|---|---|
| API authentication | Middleware + `test_api_auth_http.py`, `test_api_auth_middleware.py` | Run CI; test path normalization, proxy headers, and every route |
| Constant-time key compare | `hmac.compare_digest` in `security.py` | Review secret generation/storage/rotation and timing at application boundary |
| Tenant separation | Tenant principal attached to request state; ownership checks in docking routes | Review every API and worker path, task cancellation, result payloads, and tenant lifecycle |
| Task ownership | Owner stored before enqueue; foreign/unknown IDs mapped to 404 | Exercise concurrent requests, TTL expiry, Redis failover and cleanup edge cases |
| Quotas | Atomic Lua reservations; integration tests exist | Run Redis CI; test high-concurrency load, UTC boundary, and rollback under partial failures |
| Input validation | Pydantic limits, PDB validation, exhaustiveness bounds | Review all downstream parsers and worker resource limits; fuzz malformed SMILES |
| Sensitive logging | Generic exception responses in reviewed ownership/queue paths | Review every logger, traceback, task result, and third-party client |
| Network exposure | Redis has no host port in Compose; API binds published port 8000 | Confirm firewall, TLS, reverse proxy, bind address, production network and container hardening |
| MCP boundary | README describes trusted local stdio use | Inspect all tools/annotations and ensure no untrusted remote transport is exposed |
| Dependencies / CI | Security workflows present | Execute workflows and review dependency alerts, pinned actions, and supply-chain policy |

## Priority next steps

1. Run the existing security workflow and preserve the exact run URL and commit SHA.
2. Review every route and worker for authentication, authorization and tenant propagation.
3. Add tests for path normalization, rate limiting, secret rotation, log redaction and production deployment exposure.
4. Review Docker image provenance, pinned dependencies, container privileges and network policy.
5. Commission independent peer review before marketing any service as a formal security audit.

## Severity and reporting

Use CVSS 4.0 as a supporting prioritization framework, but explain business impact in plain language. A finding must include affected component, preconditions, reproducible steps, observed result, expected result, impact, evidence, and remediation. Do not label a control "passed" until the relevant test has actually run.

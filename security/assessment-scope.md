# Security Self-Assessment: Scope and Evidence Matrix

**Target:** BioChem MCP Gateway  
**Assessment type:** Maintainer-led documentation review / preliminary control inventory  
**Assessment date:** 2026-12-29  
**Status:** Preliminary; source-level verification and CI evidence still required

## Scope

This preliminary inventory is limited to security controls described in the repository's public README. It does not constitute a code audit or penetration test.

Out of scope:
- Smart contracts, blockchain consensus, wallets, bridges, and DeFi protocol logic.
- Live production testing or testing of third-party services.
- Cloud account configuration not present in the repository.
- Cryptographic design review beyond documented secret-handling statements.

## Evidence matrix

| Control area | Publicly documented design | Verification still required |
|---|---|---|
| API authentication | `X-API-Key` required for `/api/`; health probes public | Inspect middleware/dependencies; test missing, invalid, malformed, and valid credentials |
| Production fail-closed | Production rejects missing/invalid auth configuration | Inspect startup/config validation; add tests for every invalid configuration |
| Tenant separation | Tenant keys map to stable tenant IDs | Verify tenant identity propagation across every route and background job |
| Task ownership | Polling/SSE check ownership; unknown, expired, and cross-tenant IDs return same 404 | Test tenant A vs tenant B, unknown IDs, expiry, Redis outage, and race conditions |
| Quotas | Redis Lua reservations described as atomic | Inspect scripts; test concurrent reservations, rollback, UTC reset, and Redis failure |
| Input handling | Molecular inputs described as bounded and validated | Inspect schemas and limits; test oversized, malformed, nested, and adversarial inputs |
| Sensitive logging | Sensitive molecular inputs should not be logged | Inspect all log/error paths; test exception and validation paths with sentinel strings |
| Operational exposure | Redis private to Compose network; production docs disabled | Inspect Compose, deployment manifests, reverse-proxy settings, and production route map |
| MCP boundary | stdio server intended for trusted local runtime; no remote MCP auth | Verify deployment topology and document trust boundary prominently |

## Minimum reproducible test plan

1. Missing API key returns 401/403 for protected API routes.
2. Invalid API key returns the same class of denial without revealing tenant existence.
3. Public health endpoints expose no secrets, tenant metadata, or internal diagnostics.
4. Tenant A cannot read, stream, cancel, or infer Tenant B's task.
5. Unknown and cross-tenant task IDs are externally indistinguishable where documented.
6. Redis unavailable during an ownership check causes a safe denial, not an allow.
7. Concurrent quota reservations never exceed the configured limit.
8. Failed queue submission releases a reservation where recovery is possible.
9. Oversized and malformed molecular inputs are rejected before expensive work.
10. Logs and exception responses do not contain submitted molecular data or credentials.
11. Production mode does not expose interactive API documentation.
12. Configuration errors fail startup rather than silently weakening authentication.

## Severity and reporting

Use CVSS 4.0 as a supporting prioritization framework, but explain business impact in plain language. A finding must include affected component, preconditions, reproducible steps, observed result, expected result, impact, evidence, and remediation. Do not label a control "passed" until the relevant test has actually run.

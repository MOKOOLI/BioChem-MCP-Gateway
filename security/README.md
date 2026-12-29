# Security Engineering Portfolio

This directory contains a transparent, evidence-led security engineering portfolio for the BioChem MCP Gateway.

## Status and limitations

- This is a **maintainer self-assessment and service demonstration**, not an independent audit, certification, penetration test, or guarantee of security.
- The current public README documents several security controls. Those statements are project documentation and must be verified against source code, configuration, and CI before being represented as tested findings.
- No live production endpoint, customer data, private key, wallet, or third-party system was tested as part of this documentation change.
- No smart-contract audit is claimed. Solidity/EVM review is a separate capability that requires dedicated code samples, test evidence, and review experience.

## Document set

- [Assessment scope and evidence matrix](assessment-scope.md)
- [Client service overview](client-one-pager.md)
- [Security review report template](report-template.md)

## Evidence currently documented by the project README

The README describes:
- API authentication using `X-API-Key` for `/api/` routes, with public health probes.
- Fail-closed behavior when production authentication is missing or misconfigured.
- Tenant-specific API keys, with minimum secret length and environment-managed provisioning.
- Tenant ownership checks for asynchronous docking task status and streaming.
- Quotas and concurrency reservations backed by Redis, including fail-closed behavior when ownership cannot be checked.
- Bounded and validated molecular inputs and a stated policy against logging sensitive molecular inputs.
- Production API documentation routes disabled.

These are **documented design claims**, not independently confirmed results. The next engineering step is source-level verification and reproducible tests for each row in the evidence matrix.

## Responsible testing

Only test systems for which written authorization and a clearly defined scope exist. Prefer local test fixtures, mocks, and staging environments. Never access customer data, disrupt services, exfiltrate secrets, or test out-of-scope assets.

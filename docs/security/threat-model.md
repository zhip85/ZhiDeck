# BeeWork threat model

## Scope and trust boundaries

BeeWork accepts traffic from the tenant console, employee portal, public website/H5 widgets and tenant API clients. The API and Worker trust PostgreSQL as the business source of truth and call LiteLLM, Dify, Langfuse, SMTP, object storage, Vault and optional scanners across explicit integration boundaries. Tenant-controlled URLs and uploaded files are hostile input.

## Assets

- tenant data, conversations, documents, memories and audit records;
- session, API, model-provider, channel and integration credentials;
- immutable published agent configuration and billing/usage records;
- platform administration and cross-tenant isolation controls.

## Principal threats and controls

| Threat | Required controls | Regression evidence |
|---|---|---|
| Cross-tenant IDOR | tenant-scoped dependencies, resource-scope 404, database tenant constraints | domain isolation tests and route coverage tests |
| XSS and clickjacking | escaped component rendering, no inline scripts, CSP, frame policy | renderer tests and security-header tests |
| CSRF and hostile origins | Strict cookies, CSRF token on writes, same-origin console, per-channel widget allow-list | authentication and widget-origin tests |
| SSRF / rebinding | public HTTPS validation, DNS/IP checks at connect time, controlled tool executor | conventions and tool-executor SSRF cases |
| Prompt injection / tool escalation | capability allow-list, tenant scope, execution policy, PII stages, no arbitrary code | runtime and tool policy tests |
| Malicious uploads | size/type limits, isolated object keys, malware scan, attachment download headers | object-store and malware tests |
| Secret leakage | encryption or hashing at rest, masking, structured log redaction, secret scanning | secret sentinel tests and gitleaks |
| Dependency compromise | locked installs, vulnerability/license scanning, SBOM, pinned production images | supply-chain CI job |

## Residual risks

External model and knowledge providers receive the data explicitly sent to them. Their deployment region, retention and contract terms must be reviewed per installation. A clean automated scan does not replace penetration testing or legal review of licenses. Production administrators must keep management endpoints private and rotate credentials after suspected exposure.

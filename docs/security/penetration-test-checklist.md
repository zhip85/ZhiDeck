# External penetration test readiness

Before testing, provide an isolated environment, two ordinary tenants, platform and tenant administrator accounts, employee accounts, API keys with different scopes, public widget channels, sample uploads, and disposable integration credentials.

The test scope must cover:

- authentication, lockout, MFA, session fixation, logout and CSRF;
- tenant and organization IDOR across every resource identifier and export/download route;
- platform/tenant/employee role escalation and hidden direct URLs;
- CORS, CSP, clickjacking, cache behavior and hostile widget origins;
- SSRF, DNS rebinding, redirects and internal-address encodings for every configurable URL;
- upload polyglots, archive bombs, filename/header injection and malware-scanner failure modes;
- prompt injection, capability substitution, tool argument injection and cross-tenant tool access;
- secret exposure in errors, logs, audit events, approval diffs, traces and generated SBOM artifacts;
- rate limits, streaming cancellation, queue replay and concurrency-sensitive quota operations.

Do not use production data. Record endpoint, role, tenant, request ID, impact and reproducible evidence for every finding. Rotate all credentials and remove test data after the engagement.

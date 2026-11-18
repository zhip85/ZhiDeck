# Third-party license review gate

The CI `supply-chain` job generates a CycloneDX SBOM and runs Trivy's license scanner over the exact lock files. The SBOM is the versioned dependency inventory for each build; it must be retained with the build evidence.

The following bundled or operational dependencies require explicit review before commercial distribution or managed-service launch:

| Component | Review focus | Current treatment |
|---|---|---|
| BeeWork | source-available additional conditions | governed by repository `LICENSE` and `COMMERCIAL.md` |
| LiteLLM | open-source core versus enterprise-only features | BeeWork uses documented model/team/key/spend APIs only |
| Dify | upstream license and additional commercial conditions | external knowledge service; not redistributed by the web image |
| Langfuse | open-source versus commercial feature boundary | external tracing service through public APIs |
| MinIO or another S3 service | AGPL/network-service implications and distribution model | not bundled; operator selects an S3-compatible service |
| ClamAV | GPL distribution obligations | optional external scanner, not linked into BeeWork |

Any SBOM item reported as AGPL, SSPL, BUSL, Commons Clause, non-commercial, unknown or unlicensed blocks release until the development lead and legal reviewer record a decision. Automated classification is evidence, not legal advice.

# ZhiDeck

[简体中文](./README.zh-CN.md)

ZhiDeck is a multi-tenant, multi-agent AI platform for enterprises. Teams build and test agents in a tenant workspace, connect knowledge and tools, and publish approved versions to websites, mobile web pages, and a public API. Employees can use agents through a dedicated AI portal. Platform operators manage tenants, plans, models, and platform-wide policies from a separate console.

## Core capabilities

- **Agent development and release** — Configure agents, run test cases, route work to specialist agents, and publish immutable versions through approval workflows. Compare releases and roll back when needed.
- **Knowledge and tools** — Connect Dify knowledge bases for document and FAQ retrieval with citations. Extend agents with skills, MCP connections, API plugins, and Dify Chatflow or Workflow connections.
- **Orchestration and governance** — Apply PII and safety policies, rewrite questions with tenant terminology, use long-term memory, and route requests. Manage roles, tenant API keys, and hash-chained audit logs.
- **Channels and employee portal** — Deliver agents through website widgets, mobile web, and a versioned public API. The employee portal offers conversations, projects, and an AI app library, with administrator controls for apps and seat assignments.
- **Platform operations** — Manage tenant lifecycles, plans, quotas, model access, and usage. Track conversations and feedback and integrate with Langfuse for tracing.

See the [task board](./docs/tasks/README.md) and [development status](./docs/development-status.md) for implementation and verification status.

## ToA metrics demo

In the tenant console, open **ToA app → Metrics overview** to query an Asia/Shanghai calendar month. The demo follows synthetic policy records from import and agent assignment through policy lookups, deduplication, monthly aggregation, and display in ZhiDeck.

![ToA metrics overview for October 2026, showing 50.0% usage and N/A for renewal and conversion](./docs/demo/toa-metrics/screenshots/metrics-overview.png)

| Metric | What it measures | October 2026 demo |
| --- | --- | --- |
| Agent assistant usage | Share of activated agents who completed a qualifying business action in the month | **50.0% (1 of 2)** |
| Renewal rate difference | Renewal rate for eligible expiring policies in the assistant-user group minus the rate for the non-user group, in percentage points | **N/A**. Renewal outcomes, the policy ledger at expiry, and policy assignment snapshots are missing. |
| Add-on or upgrade conversion | Share of unique original policies with a qualifying contact that had an attributable, confirmed add-on or upgrade on or after the contact in the same month | **N/A**. Policy assignment snapshots, attributable contacts, and confirmed add-on or upgrade outcomes are missing. |

The renewal comparison is observational. The overview distinguishes a measured **0%**, **N/A** for a zero denominator, and **N/A** with a list of missing sources.

![Close-up of the missing data sources listed on the renewal and conversion cards](./docs/demo/toa-metrics/screenshots/metrics-disclosure.png)

To run this demo, use the separate ToA service and synthetic data described in the [demo guide](./docs/demo/toa-metrics/README.md). See the [changelog](./CHANGELOG.md) for release history.

## Quick start

Install Git, Docker Desktop, and the Docker Compose plugin. Clone and start ZhiDeck from a terminal.

```bash
git clone https://github.com/zhip85/ZhiDeck.git
cd ZhiDeck
cp .env.example .env
docker compose up --build -d
docker compose ps
```

Wait for services with health checks to report `healthy`. LiteLLM may still be `starting` when Compose returns. Then check Web and API readiness.

```bash
curl -fsS -o /dev/null -w 'Web HTTP %{http_code}\n' http://localhost:5173/
curl -fsS http://localhost:8000/health/ready
```

Expect `Web HTTP 200` and an API response containing `"status":"ok"`. Open the [workspace](http://localhost:5173/) or [employee portal](http://localhost:5173/portal). The [quick-start guide](./docs/quick-start.md) covers first sign-in, bootstrap accounts, ports, and optional services.

## Architecture

A React and Vite frontend connects to a FastAPI control plane. PostgreSQL is the system of record and backs the job queue. Workers execute agent runs with LangGraph, and Valkey handles caching, rate limiting, and live event notifications. ZhiDeck uses LiteLLM for model access, Dify for knowledge retrieval, and Langfuse for tracing.

- [Architecture and engineering conventions](./docs/architecture.md)
- [Production deployment and Helm prerequisites](./docs/ops/deploy.md)
- [Scene-pack authoring guide, template, and example](./docs/scene-pack-guide.md)
- [Local performance baseline and SQL timings](./docs/ops/performance.md)
- [Repository instructions for contributors](./AGENTS.md)

## License

Copyright (c) 2026 LiZhi

The [ZhiDeck Open Source License](./LICENSE) is a source-available license based on Apache License 2.0 with additional conditions. Personal use, internal use within an organization and its affiliates, and separate deployments for individual customers are permitted without a commercial license, subject to the license terms.

Operating one deployment for two or more customers outside your organization and its affiliates requires explicit written authorization from the copyright holder. Removing or modifying the logo or copyright information in the console or applications requires a commercial license. Platform edition components outside this repository are outside the scope of the repository license.

For commercial authorization, see [commercial licensing](./COMMERCIAL.md) or contact <zhip85@users.noreply.github.com>. For contributions, see the [contribution guide](./CONTRIBUTING.md) and [CLA](./CLA.md).

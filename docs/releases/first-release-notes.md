# ZhiDeck v0.1.0

[简体中文](#简体中文)

## English

ZhiDeck is a multi-tenant AI platform for building, governing, and delivering enterprise agents.

- **Build and deliver agents.** Configure and test agents, connect Dify knowledge and tools, and delegate to specialist agents. Publish approved, immutable versions with rollback. Serve agents through the employee portal, website widgets, mobile web, and a versioned public API.
- **Operate and govern.** Manage tenant roles, audit logs, plans, quotas, and model access. LiteLLM provides model access, Dify provides retrieval, and Langfuse provides tracing.
- **Follow ToA metrics from policy activity to the dashboard.** Import synthetic policies, assign them to agents, and record qualifying policy lookups. The metrics overview aggregates activity by Asia/Shanghai calendar month. For October 2026, eight submitted lookups became seven distinct events, and one of two activated agents used the assistant (**50.0%**). Renewal rate difference and add-on or upgrade conversion show **N/A** with missing-source lists. Reconciliation of both outcome metrics awaits authoritative source data. The renewal comparison is observational.

### Deploy ZhiDeck

- **Local evaluation** with Docker Compose. Clone the repository, copy `.env.example` to `.env`, and run `docker compose up --build -d`. [Quick-start guide](https://github.com/zhip85/ZhiDeck/blob/main/docs/quick-start.md)
- **Single-host production** with `compose.prod.yaml`. Configure production secrets and DNS, and use Caddy for TLS. [Compose deployment](https://github.com/zhip85/ZhiDeck/blob/main/docs/ops/deploy.md#single-host-compose)
- **Kubernetes** with the Helm chart at `deploy/helm/zhideck`. Provision secrets and verify the cluster can pull the API, Worker, and Web images. [Helm deployment](https://github.com/zhip85/ZhiDeck/blob/main/docs/ops/deploy.md#kubernetes-and-helm)

The live ToA demo requires a separate ToA source checkout. The README includes screenshots you can view immediately. ZhiDeck is available under the source-available ZhiDeck Open Source License. [README and demo screenshots](https://github.com/zhip85/ZhiDeck#toa-metrics-demo) · [Demo guide](https://github.com/zhip85/ZhiDeck/blob/main/docs/demo/toa-metrics/README.md) · [License](https://github.com/zhip85/ZhiDeck/blob/main/LICENSE)

## 简体中文

ZhiDeck 是面向企业的多租户 AI 平台，支持搭建、治理和交付智能体。

- **搭建与交付智能体。** 配置、测试智能体，连接 Dify 知识库和工具，并委派给专用智能体。经审批发布不可变版本，支持回滚。通过员工门户、网站挂件、H5 和版本化开放 API 提供服务。
- **运营与治理。** 管理租户角色、审计日志、套餐、配额和模型访问。通过 LiteLLM 调用模型、Dify 检索知识、Langfuse 追踪调用。
- **从保单业务动作查看 ToA 指标。** 导入合成保单并匹配到代理人，记录有效查保单动作，再按上海自然月汇总到指标总览。2026 年 10 月样例中，8 条查保单记录去重后为 7 条，2 位已激活代理人中有 1 位使用助手（**50.0%**）。续保率差值与加保／升档转化率显示 **N/A** 并列出缺失来源，两项结果仍待权威来源数据完成数值对账。续保率差值用于观察性比较。

### 部署 ZhiDeck

- **本地体验**使用 Docker Compose。克隆仓库，将 `.env.example` 复制为 `.env`，运行 `docker compose up --build -d`。[快速开始](https://github.com/zhip85/ZhiDeck/blob/main/docs/quick-start.md)
- **单机生产部署**使用 `compose.prod.yaml`，配置生产密钥与域名，由 Caddy 提供 TLS。[Compose 部署指南](https://github.com/zhip85/ZhiDeck/blob/main/docs/ops/deploy.md#single-host-compose)
- **Kubernetes 部署**使用 `deploy/helm/zhideck` 下的 Helm Chart。准备 Secret，并确认集群可以拉取 API、Worker 与 Web 镜像。[Helm 部署指南](https://github.com/zhip85/ZhiDeck/blob/main/docs/ops/deploy.md#kubernetes-and-helm)

现场运行 ToA 演示需要单独的 ToA 源码检出，README 中可直接查看截图。ZhiDeck 采用源码可用的 ZhiDeck Open Source License。[中文 README 与演示截图](https://github.com/zhip85/ZhiDeck/blob/main/README.zh-CN.md#toa-指标闭环演示) · [演示指南](https://github.com/zhip85/ZhiDeck/blob/main/docs/demo/toa-metrics/README.md) · [许可证](https://github.com/zhip85/ZhiDeck/blob/main/LICENSE)

# Changelog / 更新日志

## Unreleased / 待发布

### First public release / 首个公开版本

- **Agents and delivery / 智能体与发布**

  Build and test agents, delegate to specialist agents, and publish approved, immutable versions with rollback. Deliver agents through the employee portal, website widgets, mobile web, or the public API.

  搭建、测试智能体并委派给专用智能体，经审批发布不可变版本并支持回滚。通过员工门户、网站挂件、H5 或开放 API 提供服务。
- **Integrations and governance / 集成与治理**

  Use LiteLLM for model access, Dify for knowledge retrieval, and Langfuse for tracing. Manage tenant roles, audit logs, model access, and usage.

  经 LiteLLM 调用模型、Dify 检索知识、Langfuse 追踪调用，并管理租户角色、审计日志、模型访问与用量。
- **ToA metrics / ToA 指标闭环**

  Follow synthetic policy activity into a monthly dashboard showing agent assistant usage, renewal rate difference, and add-on or upgrade conversion. The October 2026 sample shows **50.0% (1 of 2)** usage and **N/A** with missing-source disclosures for both outcome metrics. Reconciliation of the two outcome metrics awaits authoritative source data.

  从合成保单业务动作到月度总览，查看代理人助手使用率、续保率差值和加保／升档转化率。2026 年 10 月样例使用率为 **50.0%（1 / 2）**，两项业务结果均显示 **N/A** 并披露缺源。两项业务结果的数值对账仍待权威来源数据。
- **Deployment / 部署**

  Start locally with Docker Compose, deploy on one host with production Compose, or deploy to Kubernetes with Helm using images the cluster can pull.

  支持 Docker Compose 本地体验、生产 Compose 单机部署及 Kubernetes Helm 部署。Helm 需要集群可拉取的镜像。

[First release notes draft / 首发说明草稿](./docs/releases/first-release-notes.md) · [Quick start / 快速开始](./docs/quick-start.md) · [Deployment / 部署指南](./docs/ops/deploy.md)

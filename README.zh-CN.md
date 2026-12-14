# ZhiDeck

[English](./README.md)

ZhiDeck 是面向企业的多租户、多智能体 AI 平台。团队可以在租户工作区搭建和测试智能体，接入知识库和工具，并将通过审批的版本发布到网站、H5 页面和开放 API。员工可以通过独立的 AI 门户使用智能体。平台运营方在单独的后台管理租户、套餐、模型和平台级规则。

## 核心能力

- **智能体开发与发布** — 配置智能体、运行测试用例、将任务委派给专用智能体，并通过审批流程发布不可变版本。支持版本比较和回滚。
- **知识与工具** — 接入 Dify 知识库，检索文档和 FAQ 并为回答提供引用。通过 Skill、MCP 连接、API 插件和 Dify Chatflow 或 Workflow 连接扩展智能体。
- **编排与治理** — 执行 PII 与安全策略，按租户术语改写问题，使用长期记忆并进行请求路由。管理角色、租户 API 密钥和哈希链审计日志。
- **渠道与员工门户** — 通过网站挂件、H5 和版本化的开放 API 发布智能体。员工门户提供对话、项目和 AI 应用库，管理员可管理应用与席位分配。
- **平台运营** — 管理租户生命周期、套餐、配额、模型访问与用量。查看会话和反馈，并通过 Langfuse 集成追踪调用。

实现和验证进度见[任务看板](./docs/tasks/README.md)和[开发进度](./docs/development-status.md)。

## ToA 指标闭环演示

在租户控制台打开 **ToA 应用 → 指标总览**，按上海自然月查询。演示从合成保单导入与代理人匹配开始，经查保单、去重、按月汇总，最终在 ZhiDeck 展示。

![2026 年 10 月 ToA 指标总览，代理人助手使用率为 50.0%，续保和转化显示 N/A](./docs/demo/toa-metrics/screenshots/metrics-overview.png)

| 指标 | 统计口径 | 2026 年 10 月样例 |
| --- | --- | --- |
| 代理人助手使用率 | 当月执行过有效业务动作的代理人占已激活代理人的比例 | **50.0%（1 / 2）** |
| 续保率差值 | 对当月可归属的有效到期保单，使用组续保率减去未使用组续保率，单位为百分点 | **N/A**。缺少续保结果、到期时点保单台账和保单归属快照。 |
| 加保／升档转化率 | 对有有效触达的原保单去重，计算触达当日或之后、同月内形成可归因且已确认的加保或升档的比例 | **N/A**。缺少保单归属快照、可归因触达和已确认的加保及升档结果。 |

续保率差值用于观察性比较。总览分别呈现有效 **0%**、零分母的 **N/A**，以及附来源清单的缺源 **N/A**。

![续保与转化卡片上列出的缺失数据来源](./docs/demo/toa-metrics/screenshots/metrics-disclosure.png)

复跑演示需另启 ToA 服务并导入合成数据，操作见[演示指南](./docs/demo/toa-metrics/README.md)。版本变更见[更新日志](./CHANGELOG.md)。

## 快速开始

安装 Git、Docker Desktop 和 Docker Compose 插件，然后在终端克隆并启动 ZhiDeck。

```bash
git clone https://github.com/zhip85/ZhiDeck.git
cd ZhiDeck
cp .env.example .env
docker compose up --build -d
docker compose ps
```

等待配置了健康检查的服务显示为 `healthy`。Compose 命令返回时，LiteLLM 可能仍为 `starting`。随后检查首页和 API 是否就绪。

```bash
curl -fsS -o /dev/null -w 'Web HTTP %{http_code}\n' http://localhost:5173/
curl -fsS http://localhost:8000/health/ready
```

首页应返回 `Web HTTP 200`，API 响应应包含 `"status":"ok"`。打开[工作区](http://localhost:5173/)或[员工门户](http://localhost:5173/portal)。首次登录、初始化账号、端口与可选服务见[快速开始指南（英文）](./docs/quick-start.md)。

## 架构概览

前端使用 React 和 Vite，控制面使用 FastAPI。PostgreSQL 保存业务数据和任务队列。Worker 通过 LangGraph 执行智能体任务，Valkey 提供缓存、限流和实时事件通知。ZhiDeck 通过 LiteLLM 调用模型，通过 Dify 检索知识，通过 Langfuse 追踪调用。

- [架构与工程规范（英文）](./docs/architecture.md)
- [生产部署和 Helm 前置条件](./docs/ops/deploy.zh-CN.md)
- [企业部署手册](./docs/ops/enterprise-deployment.zh-CN.md)
- [ERP 对接方案](./docs/integrations/erp-integration.zh-CN.md)
- [场景包开发指南、模板与示例](./docs/scene-pack-guide.zh-CN.md)
- [本地性能基线与 SQL 耗时](./docs/ops/performance.md)
- [仓库贡献须知](./AGENTS.md)

## 许可证

Copyright (c) 2026 LiZhi

[ZhiDeck Open Source License](./LICENSE) 是在 Apache License 2.0 基础上附加条件的源码可用许可证。个人自用、组织及其关联机构内部使用，以及为各客户分别部署独立实例，按许可证条款可免费使用。

使用同一套部署为本组织及其关联机构之外的两个或更多客户提供多租户服务，须获得著作权人明确的书面授权。移除或修改控制台或应用中的标识或版权信息，须取得商业许可证。仓库之外的平台版组件不在本仓库许可证的适用范围内。

商业授权见[商业许可说明](./COMMERCIAL.md)，或联系 <zhip85@gmail.com>。贡献代码前请阅读[贡献指南](./CONTRIBUTING.md)和[贡献者许可协议](./CLA.md)。

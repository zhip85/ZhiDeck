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

## 快速开始

安装 Git、Docker Desktop 和 Docker Compose 插件。默认部署需要本机的 4000、5173、5432、6379、8000 和 8025 端口。如果本机已在运行一套服务，请先按[第二套部署说明（英文）](./docs/quick-start.md#start-the-development-stack)配置隔离项目。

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
- [Compose 或 Helm 生产部署（英文）](./docs/ops/deploy.md)
- [仓库贡献须知](./AGENTS.md)

## 许可证

Copyright (c) 2026 LiZhi

[ZhiDeck Open Source License](./LICENSE) 是在 Apache License 2.0 基础上附加条件的源码可用许可证。个人自用、组织及其关联机构内部使用，以及为各客户分别部署独立实例，按许可证条款可免费使用。

使用同一套部署为本组织及其关联机构之外的两个或更多客户提供多租户服务，须获得著作权人明确的书面授权。移除或修改控制台或应用中的标识或版权信息，须取得商业许可证。仓库之外的平台版组件不在本仓库许可证的适用范围内。

商业授权见[商业许可说明](./COMMERCIAL.md)，或联系 <zhip85@users.noreply.github.com>。贡献代码前请阅读[贡献指南](./CONTRIBUTING.md)和[贡献者许可协议](./CLA.md)。

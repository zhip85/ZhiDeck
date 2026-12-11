# BeeWork

BeeWork 是面向企业的多租户 AI 智能体平台：企业在租户控制台里搭建智能体，挂载知识库和各类能力，通过编排（OC）完成安全、术语、记忆和路由，经审批发布到网站、H5、开放 API 等渠道，并在同一平台上测试、运营和治理；员工还可以通过独立的 AI 员工门户使用智能体。BeeWork 运营方在平台运营后台管理租户、套餐、模型和平台级规则。

核心产品闭环已经可以运行（智能体、知识库、能力、渠道、发布、会话与门户），仍有一批任务待验收或待开发，进度以[任务看板](./docs/tasks/README.md)和[开发进度](./docs/development-status.md)为准，不要只看本页的概述。

参与开发先读 [`AGENTS.md`](./AGENTS.md)。文档分工：[工程规范](./docs/architecture.md)、[任务看板](./docs/tasks/README.md)、[路线图与决策](./docs/technical-plan.md)、[开发进度](./docs/development-status.md)、[PRD](./docs/BeeWork-PRD.md)、[运行时架构](./docs/architecture-runtime-v2.md)。

## 已有的能力

下面是按模块的概述，“有条件”指功能已完成但有未验证的前提（例如缺少真实供应商密钥），细节见任务看板和各任务文件。

| 模块 | 已有 |
|---|---|
| 租户控制台：组织与身份 | 组织架构、成员与邀请（邮件）、内置与自定义角色、哈希链审计日志与导出、登录失败锁定与会话超时、MFA、站内通知、通知规则与外部通道、事件 Webhook、租户 API 密钥 |
| 智能体 | 创建向导、详情与配置检查、测试台与测试用例、审批驱动的发布、不可变版本与对比回滚、多智能体协作（一层叶子智能体）、提示词 AI 生成建议 |
| 编排（OC） | PII 与安全基线执行、术语表与问题改写、长期记忆、组件编排、L2 意图判断（路径 A 直达 / 路径 B 交给智能体规划）与 L3 规划 |
| 知识 | 知识库、文档上传与解析、FAQ（发布 / 下架 / 过期）、挂载与运行时检索、回答引用；引擎为 Dify（已用真实环境验证），RAGFlow 为可选实现、未对接真实实例 |
| 能力 | Skill（上传、安全检查、运行时加载）、MCP 连接、API 插件、Chatflow / Workflow 连接（Dify 应用）；受控工具执行器与统一的超时、重试、熔断策略；每项能力在自己的页面里设置意图描述与调用方式 |
| 渠道 | 网站挂件、H5、开放 API；平台、租户、智能体、渠道四级体验继承与体验编辑器；租户组件库与组件编辑器；渠道体验窗口按渠道类型呈现。WhatsApp、微信公众号、企业微信暂缓 |
| 运营 | 实时会话、会话详情、反馈与质量分、调用追踪（Langfuse，待验收） |
| AI 员工门户 | 管理员端的应用管理、门户设置、成员与席位分配、使用分析；员工端的对话、项目、AI 应用库与个人中心，路由为 `/portal/*` |
| 平台运营后台 | 租户创建与生命周期（含双人复核）、套餐版本、权益与配额、订阅与用量汇总、模型目录与 LiteLLM 同步、环境模型配置、平台 PII 与安全基线、行业术语、平台审计、集成状态 |
| 合规与运维 | 中国大陆区域合规（备案模型、生成内容标识，待验收）、KMS 信封加密与密钥轮换、对象存储适配与上传病毒扫描、备份与恢复（WAL-G，已做本机演练，生产级演练待做）、平台可观测（Prometheus / Grafana） |

**还没做或暂缓**（节选）：评测与发布门禁、转人工与坐席工作台、SSO / LDAP / 企业微信登录、WhatsApp 与微信渠道、Skill 步骤编排执行器、Helm 部署与私有化开关、安全加固与供应链门禁、配额告警、BYOK 自有模型密钥。完整清单见[任务看板](./docs/tasks/README.md)。

## 本地启动

需要 Docker Desktop 和 Docker Compose v2。

```bash
cp .env.example .env
```

`.env.example` 使用仅供本机开发的默认密码；如需修改，确保 `DATABASE_URL` 中的密码与 `POSTGRES_PASSWORD` 一致。`.env` 仅用于本地开发，不要提交或用于生产环境。随后启动：

```bash
docker compose up --build -d
docker compose ps
```

若 Docker 构建时无法连接默认 Python 包索引，可在 `.env` 中设置可用的 `PIP_INDEX_URL` 镜像地址后重试构建。

默认启动的服务：`web`（前端）、`api`（后端）、`worker`（任务队列与后台任务）、`postgres`、`valkey`、`litellm`（AI 网关）、`mailpit`（本地邮件接收）。`litellm-db-init` 是一次性初始化容器，创建 LiteLLM 使用的 `litellm` 库后退出，退出状态 0 是正常的。其余服务按需用 profile 启动：

| profile | 服务 | 作用 |
|---|---|---|
| `pii` | `presidio-analyzer` | PII 识别 |
| `clamav` | `clamav` | 上传文件病毒扫描 |
| `observability` | `prometheus`、`grafana` | 平台指标与仪表盘 |
| `fake-ragflow` | `ragflow-fake` | 本地假的 RAGFlow，仅用于测试 |

例如 `docker compose --profile observability up -d`。

本地 Compose 默认关闭病毒扫描，上传会标记为 `skipped`。如需恢复扫描，运行
`DEV_MALWARE_SCANNER=clamav docker compose --profile clamav up -d clamav api worker`，
并为 ClamAV 病毒库预留约 1 GB 内存。

开发和生产前端分别使用 `beework-web-dev` 与 `beework-web-prod` 镜像，避免两种构建互相覆盖。生产验证仍需使用独立的 Compose 项目，见 [生产部署](docs/ops/deploy.md)。

| 地址 | 说明 |
|---|---|
| <http://localhost:5173> | 前端工作台；AI 员工门户在 `/portal` |
| <http://localhost:8000/docs> | 后端 API 文档（OpenAPI） |
| <http://localhost:8025> | Mailpit，查看邀请等邮件 |
| <http://localhost:3001> | Grafana（需要 `observability` profile） |

首次启动时，API 会运行 Alembic 数据库迁移，并在开发环境创建一组分离的本地账号：

```text
SaaS 平台管理员：platform@beework.dev / BeeWork-Platform-2026!
平台复核管理员：  reviewer@beework.dev / BeeWork-Reviewer-2026!（用于双人复核）
企业管理员：      admin@beework.dev / Beework-Dev-2026!
```

登录页可分别选择“企业工作区”或“SaaS 平台管理”。平台管理员没有企业成员关系，不能直接进入企业工作区；企业管理员只管理所属企业，不能查看或操作平台租户。平台创建企业时会建立独立的首位企业管理员账号，不会把平台管理员加入新企业。创建租户需要填写企业管理员姓名、邮箱和初始密码，并通过安全渠道交付凭据。

以上默认凭据仅用于本地开发。可通过 `BOOTSTRAP_ADMIN_*` 和 `BOOTSTRAP_PLATFORM_ADMIN_*` 环境变量分别配置；两组邮箱必须不同。生产环境必须关闭开发引导（`ENVIRONMENT` 设为 `production`）、设置至少 32 位随机 `AUTH_SECRET` 和独立的 `MODEL_CREDENTIALS_SECRET`、配置 `APP_ORIGIN` 为实际前端源，并启用 `AUTH_COOKIE_SECURE=true`；还应通过安全渠道建立生产平台管理员和企业管理员账号。模型凭证密钥用于解密数据库中的上游模型 API Key，必须存入密钥管理器并纳入备份/轮换流程；密钥丢失会导致已保存的凭证无法解密。

通过 `HELP_CENTER_URL` 配置工作台和平台后台的帮助中心地址（仅支持不含用户凭据的 HTTP(S) URL），链接将在新窗口打开。留空时帮助入口显示未配置；更新环境变量后需重启 API。

### 开发中容易踩的两个坑

- **拉到带数据库迁移的代码后要升级数据库**：`docker compose exec api alembic upgrade head`。否则接口会因为缺列返回 500（页面上表现为“内部错误”）。
- **改了运行时、检索等后端代码后要重启 worker**：`docker compose restart worker`。`api` 会热重载，`worker` 不会；worker 还在跑旧代码时，对话会失败并显示“运行时内部错误”。

### 验证与测试

验证服务就绪：

```bash
curl http://localhost:8000/health/ready
```

运行测试：

```bash
# SQLite 单元测试（PostgreSQL 专用测试会跳过）
docker compose exec api python -m unittest discover -s /app/tests
# 完整套件：在一次性数据库 beework_test 上做迁移升降级，并运行 PostgreSQL 并发/触发器测试
./scripts/test-postgres.sh
# 静态检查
(cd backend && uvx ruff@0.14.0 check .)
docker compose exec web sh -c "npx tsc -b && npm run lint"
```

`scripts/` 下还有端到端检查脚本（网关、知识库、检索、运行时、开放 API、邮件、用量等，以 `check_` 开头），需要对应的服务或真实密钥。CI（`.github/workflows/ci.yml`）在 push/PR 时执行同样的检查。

停止容器但保留数据库卷：

```bash
docker compose down
```

本地数据库和 Valkey 端口只绑定到 `127.0.0.1`。当前数据库密码默认值仅适用于本地开发；生产环境必须使用密钥管理和专用部署配置。

## 接口与约定

完整接口见 <http://localhost:8000/docs>；对外的开放 API 使用版本化路径 `/v1`（文档在 `/v1/docs`），租户用 API 密钥调用。

- **会话**：浏览器使用 HttpOnly Cookie，状态变更请求还需 `X-CSRF-Token`；租户级接口通过 `X-Tenant-ID` 指定企业。
- **并发控制**：可编辑的资源带 `row_version`，保存时带回，冲突返回 409。
- **权限**：企业成员的角色与有效权限集合由 `/api/v1/auth/me` 返回，前端据此控制导航；服务端对每个接口做权限校验，不能只依靠前端隐藏菜单。组织范围的角色和数据库复合外键保证组织、角色和成员不会跨租户。
- **审计**：新事件使用 SHA-256 哈希链，数据库触发器阻止常规 UPDATE / DELETE；这不等于外部 WORM 存储，生产仍需独立的不可变存证与访问分离。
- **成员与邀请**：邀请链接有效 7 天，令牌只以摘要存储，创建或重发时只返回一次；邀请邮件通过 SMTP 发送（本地进 Mailpit，生产配置真实的 `SMTP_HOST` 并关闭 mailpit）。暂停或移除成员会撤销其现有会话。
- **后台任务**：`worker` 从 PostgreSQL 队列取任务（文档索引、FAQ 同步、网关同步、保留期清理等）；审计事件每日清理超过 365 天的记录，也可手动执行 `docker compose exec api python -m beework.audit_maintenance`。生产部署应将 Worker 纳入编排、监控和告警。

## 第三方引擎接入

BeeWork 自研控制面和 LangGraph 运行时；模型网关、知识引擎和调用追踪使用开源产品的官方镜像或云服务，平台只调用它们的 HTTP API：

| 引擎 | 作用 | 部署 | 配置 |
|---|---|---|---|
| LiteLLM 1.106.0 | AI 网关：模型路由、租户虚拟 Key、限流、花费记录 | 本地 Compose 服务 `litellm`（<http://localhost:4000>，镜像按 digest 固定），数据存在同一 PostgreSQL 的 `litellm` 库 | `LITELLM_BASE_URL`、`LITELLM_MASTER_KEY`、`LITELLM_SALT_KEY` |
| Dify | 知识引擎：解析、切片、向量化、检索；也可作为 Chatflow / Workflow 应用的来源 | Dify Cloud（`https://api.dify.ai/v1`，工作区“知识库 API”密钥）或自托管 | `KNOWLEDGE_ENGINE=dify`、`DIFY_BASE_URL`、`DIFY_API_KEY` |
| RAGFlow（可选） | 另一种知识引擎实现，未对接真实实例 | RAGFlow Cloud（付费版才有 API Key）或自托管 | `RAGFLOW_BASE_URL`、`RAGFLOW_API_KEY` |
| Langfuse | 调用追踪与评测 | Langfuse Cloud（只用 OpenTelemetry 写入与 `/api/public/v2/*` 读取） | `LANGFUSE_HOST`、`LANGFUSE_PUBLIC_KEY`、`LANGFUSE_SECRET_KEY` |

平台总览页显示这些引擎的连接状态。模型目录保存后自动同步到 LiteLLM；“链路检查”用平台或租户的网关凭证请求 LiteLLM `/v1/models`，只校验凭证与模型权限、不调用供应商；“真实调用”需要在模型目录中填写有效的供应商 API Key。整条链路可用 `docker compose exec api python /app/scripts/check_gateway_e2e.py` 验证（会在模型目录留下已停用的 `E2E Mock Chat` 测试条目）。

Dify Cloud 对知识库请求有频率限制，批量导入 FAQ 或连续检索时可能返回 403 或超时。

## 运维文档

- [备份与恢复](./docs/ops/backup-restore.md)：WAL-G 基础备份加 WAL 归档、PITR、灾难恢复重建。
- [可观测](./docs/observability.md)、[KMS 运维](./docs/kms-operations.md)、[Webhook](./docs/webhooks.md)。

## 许可证

Copyright (c) 2026 LiZhi (Li Zhi)

BeeWork 按 [BeeWork Open Source License](./LICENSE) 发布：以 Apache License 2.0 为基础，附加三条条件。

- **可以免费使用：** 个人学习研究；企业或集团内部使用；集成商为每个客户独立部署，并保留 BeeWork 标识。
- **需要商业授权：** 用同一套部署向本企业以外的多个客户提供服务（多租户服务）；去除或替换 BeeWork 标识和版权信息；使用平台版组件（租户开通、套餐、配额与计费）。

该许可含有对多租户运营和去除标识的限制，不符合 OSI 对“开源”的定义，属于源码可用（source-available）；对外请按“BeeWork Open Source License 发布”表述。详见 [商业授权说明](./COMMERCIAL.md)。参与贡献请先阅读 [CONTRIBUTING.md](./CONTRIBUTING.md) 和 [CLA](./CLA.md)。商业授权联系：zhip85@users.noreply.github.com

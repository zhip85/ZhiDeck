# B-rest-2 ZhiDeck 环境变量与浏览器状态迁移

前置为第一批标识改名（115）。环境变量优先读取 `ZHIDECK_*` 并兼容旧名。Cookie 和浏览器存储在读取时迁移，保持登录、租户和访客会话的连续性。现役数据库和迁移版本沿用原值。验证后推送新仓 `main`，复核常驻 5173；隔离 Compose 以普通 `down` 停止。

## 变更清单

| 环境变量旧名 | 新名 |
|---|---|
| `BEEWORK_DOMAIN` | `ZHIDECK_DOMAIN` |
| `BEEWORK_DEVICE_DOMAIN` | `ZHIDECK_DEVICE_DOMAIN` |
| `BEEWORK_API` | `ZHIDECK_API` |
| `BEEWORK_DROP_FLOW_CANVAS` | `ZHIDECK_DROP_FLOW_CANVAS` |
| `BEEWORK_WORKBENCH_DATA_DIR` | `ZHIDECK_WORKBENCH_DATA_DIR` |

Compose、Caddy、Alembic 入口、Workbench 和操作脚本优先读取对应新名。域名和 API 地址取首个非空值。其他两项以新名是否设置为准，显式置空可撤销旧迁移确认值。既有 Caddyfile 可继续通过 Compose 获取同值的域名别名。历史迁移 `0051` 由 Alembic 入口桥接，迁移版本文件沿用原样。

| 浏览器旧键 | 新键 |
|---|---|
| `beework_session`、`beework_csrf` | `zhideck_session`、`zhideck_csrf` |
| `beework.activeTenant` | `zhideck.activeTenant` |
| `beework.environments` | `zhideck.environments` |
| `beework.locale` | `zhideck.locale` |
| `bw_visitor_<站点键或 h5_租户/路径>` | `zhideck_visitor_<同一后缀>` |
| `bw_conversation_<站点键或 h5_租户/路径>` | `zhideck_conversation_<同一后缀>` |

鉴权成功后迁移旧 Cookie 对，保留同一会话和剩余有效期，清除旧 Cookie，并保留原有 CSRF 来源检查、HttpOnly、SameSite、Secure 与 Path 规则。双对并存时新会话优先。注销撤销服务端会话并清除两对 Cookie。存储读取优先采用已存在的新键，否则复制旧值，写入成功后清除旧键。浏览器拒绝写入时旧值仍可读取。控制台、员工门户流式请求以及 Widget/H5 共用对应迁移协议。

数据库配置、认证密钥、数据卷命名和历史数据沿用原值。新增数据库迁移和 API 路由均为 0。

## 完成情况

### 第 1 轮

- 阶段：开发
- 执行者：Codex / GPT-6
- 日期：2026-12-11
- 结论：通过，进入自审。
- 记录：五个运行时变量及两枚 Cookie、五类 localStorage 键完成成对迁移。默认配置的 PostgreSQL 全量回归通过。

### 第 2 轮

- 阶段：Code Review（自审）
- 执行者：Codex / GPT-6
- 日期：2026-12-11
- 结论：通过，转待验收。
- Findings：无。
- 记录：核对新旧名优先级、会话剩余有效期、CSRF 与注销撤销、浏览器配额失败、独立访客会话以及现役数据库和历史迁移文件。

## 完成记录

- 第一批前置提交为 `8de42e3`，新仓主分支基线为 `85f04f3`。按本轮执行单一并快进到新仓 `main`。
- 改动覆盖认证依赖、登录与注销的 Cookie、控制台和门户的 CSRF 与浏览器存储、Widget/H5、Compose/Caddy、示例 env、Alembic 入口、Workbench 与验收脚本。修改前后的 `0051` 等历史迁移版本文件一致。
- Ruff 0.14.0 和 `git diff --check` 通过。隔离 `docker compose up -d` 正常。默认应用配置的 `./scripts/test-postgres.sh` 升级、schema 检查、降级至 base、再升级共 4 项通过，后端全量 2,386 项通过，0 失败、0 跳过。单独复核认证 44 项（含 4 项 Cookie 新增回归）与历史迁移保护 5 项，全部通过。
- Web 类型检查、lint、生产构建、i18n（31 个命名空间）、renderer、门户聊天 9 项通过。lint 有 10 条既有警告，Vite 有包体积警告。补充样式检查仅报告基线已有的 5 处 `App.css` 字号问题，本次涉及登录、偏好和请求的行为，无页面样式改动。
- Chrome 在 1440、768、390 像素三个视口复核登录后迁移、偏好优先级、认证写入、刷新和注销，并验证配额不足保留旧值。H5 在 iPhone 13 和 Pixel 5 模拟视口共 8 项通过，实测从旧键续接同一访客及对话。Widget 10 项、Open API / H5 42 项通过。
- Compose 新旧变量矩阵 4 项通过，开发与生产示例 env 可解析，两份 Caddyfile 验证通过。Workbench Rust 29 项通过，0 失败，1 项既有设备 mTLS 端到端测试忽略。
- 真实隔离 LiteLLM 网关端到端 21 项通过，验证同步、鉴权及租户访问限制。Open API、Widget 和 H5 的模型回复来自 LiteLLM `mock_response`，未调用外部模型供应商。
- 验证日志保存在 `/private/tmp/zhideck-rename-state-checks/`。常驻 5173 在验证期间返回 HTTP 200。

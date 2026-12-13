# BeeWork 开发进度与交接记录

> 当前任务状态以最新 `origin/main` 的 [任务看板](./tasks/README.md) 为准；下文日期记录是阶段快照，不应把旧记录中的“开发中 / 待验收 / 未合入”作为当前结论。分支与工作树盘点见看板“当前状态与分支核对”。

### T-208／BC-06-D 操作 ID 查询（2026-12-13，待试点联验）

- ToA 应用模块增加操作审计与 AI 调用审计入口。租户机构绑定、`toa:view` 和同值 `correlation_id` 约束查询范围，聚合 ToA 业务事件、Runtime 审计与 Langfuse 追踪摘要。两仓本地 HTTP 和 Chromium 已验证回填、待办、违规拦截及 403/404/502。生产审计与追踪待 BC-02-B 交付后在试点环境核对，见 [T-208 开发记录](./tasks/T-208-bc-partner-reports-settings.md#第-4-轮)。
- 派单 171-252 续跑复用常驻 PostgreSQL。ZhiDeck 全量 2,415 项、定向 47 项通过，ToA 后端 143 项、小程序 13 项通过。见 [T-208 续跑验证](./tasks/T-208-bc-partner-reports-settings.md#第-5-轮)。

### T-205／发布材料预备包（2026-12-13，已完成）

- 双语更新日志与首发说明涵盖功能、ToA 指标闭环和部署方式，两份 README 嵌入 152 总览和缺源截图。官网更新脚本默认离线预览，显式应用时检查匿名仓库、clone 和 LICENSE。
- 派单 158 异构验收通过，Copilot CLI（mai-code-2-flash）只读评审 `PASS`，公开材料无内部编号。22 个仓库链接与锚点、两张截图、归档官网离线预览与写入门禁均通过复核。未启动隔离栈或更新官网，真实匿名验证留待仓库公开后执行。见[任务验收记录](./tasks/T-205-public-release-kit.md#第-3-轮)。

### T-209 测试栈残留防复发（2026-12-12，已完成）

- Copilot CLI（mai-code-2-flash）复验通过，F-01、F-02 已修复，无新增 findings。ToA 冒烟独占 Compose 项目，只删除本轮四个镜像标签。三个入口统一检查可确认的本机 Docker 数据根目录，无法确认时拒启。专项 38 项通过，实际约 11.4 GiB 可用时三个入口均拒启，常驻 5173 HTTP 200。见 [T-209 第 5 轮复验记录](./tasks/T-209-test-stack-cleanup.md#第-5-轮)。

- 异构验收未通过。ToA 冒烟清理会影响已关闭的交互演示所需镜像，Docker 数据目录不可访问时也会跳过该目录的磁盘检查。验收时宿主机可用约 10.6 GiB，未启动隔离栈，常驻 5173 返回 HTTP 200。见 [T-209 第 3 轮验收记录](./tasks/T-209-test-stack-cleanup.md#第-3-轮)。

- ToA 指标冒烟、本机生产 Compose 冒烟和 T-184 PostgreSQL 门禁使用统一 15 GiB 启动检查。一次性栈在成败和可捕获中断时关闭并清理本轮卷和日期前缀工作目录。构建型冒烟删除本轮镜像标签。复用 ToA 的交互演示时，使用原演示目录关闭或重置。
- 专项 34 项及 PostgreSQL 迁移、schema 检查和全量 2,413 项通过。Ruff 0.14.0、前端类型检查／Lint／构建、Shell 和 CI 配置检查通过。真实低水位下三个入口均拒绝起栈，常驻 5173 HTTP 200。新栈收尾通过命令替身验证。见 [T-209 完成记录](./tasks/T-209-test-stack-cleanup.md#完成记录)。

### T-205／BC-03 指标总览（2026-12-12，待验收）

- 指标总览切片接入 08-D：ToA 应用页新增三项指标卡片（使用率／续保差值／加保升档转化率），按上海自然月查询，遵循 FX-METRIC-1 v1.1 的 N/A、零分母、质量标记与缺失来源披露；数据仅经 ZhiDeck 代理实时透传，不落库，无新迁移。基线含 T-204/BC-02-C 的挂载、权限与租户机构绑定。
- 隔离环境（`t205-metrics-r2`）实连 ToA `main@50e1834`：PostgreSQL 迁移升降级与全量 **2413 通过、0 失败、0 跳过**，Ruff、前端 tsc／lint／build／i18n／renderer 通过；真实 Chrome 浏览器 9/9 组通过（含 1440/768/390 视口、200% 缩放、键盘与对比度）。隔离项目已 `down`（未加 `-v`），常驻 5173 HTTP 200。JA-06 完整对账待 08-B 权威快照。见 [T-205 第 5 轮记录](./tasks/T-205-bc-partner-ops-org.md#第-5-轮)。
- JA-06 第三跑（2026-12-12）通过：FX-METRIC-1 v1.1 十月样例经真实链路 08-A（8 条上报、U04a/b 同键去重）→ 08-C → 08-D → ZhiDeck 代理 → BC-03 页面。使用率 **50.0%（1/2）**、激活率 2/2、去重事件 7；续保与转化两卡 N/A 并逐项披露三项缺源；代理 `no-store`、Bearer 不回显、404/422 透传。隔离项目 `t205-ja06` 已 `down`。08-B 数值级对账仍待权威快照。见 [T-205 第 6 轮记录](./tasks/T-205-bc-partner-ops-org.md#第-6-轮)。

- 指标闭环演示入口已入仓。隔离 Compose 使用 ToA `23df1ac`，导入并匹配合成保单，经 08-A 上报 8 条查保单事件后去重为 7 条。08-D、ZhiDeck 代理和 Chromium 中的 BC-03 结果一致，使用率 50.0%（1/2），续保及转化为 N/A 并逐项披露缺源。脚本保存截图及响应证据，执行 `down` 并保留卷，常驻 5173 HTTP 200。演示待验收。见[演示说明](./demo/toa-metrics/README.md)。

- 派单 136 演示异构验收通过。GitHub Copilot CLI（mai-code-2-flash）只读评审 `251e762`，无 findings。隔离复跑验证三项指标、页面截图和 JSON 证据，关闭项目后保留 5 个卷，常驻 5173 返回 HTTP 200。JA-06 数值级对账仍待 08-B 权威快照。见 [T-205 第 9 轮记录](./tasks/T-205-bc-partner-ops-org.md#第-9-轮)。

- 演示数据包与重置返修中。派单 141 异构验收不通过。远端 Docker 配置可使演示请求误发到本机，复制或改名后的演示目录缺少项目归属校验。常驻 5173 复核 HTTP 200。以派单 136 为基线，隔离导入 1 个机构、1 个团队、2 位代理人和 7 张保单。两次重置分别为 41.31 秒和 40.71 秒，均清除演示增量并恢复种子基线。Chromium 冒烟、PostgreSQL 迁移升降级与全量 2,413 项、Ruff 及 Web tsc／lint／build 通过。隔离项目关闭后常驻 5173 HTTP 200。见[命令手册](./demo/toa-metrics/README.md)。

- 派单 147 二跑通过，演示数据包与重置已完成。Docker 连接固定为本机 Unix socket，导入前验证两个回环 HTTP 目标属于本轮环境。Compose 项目名固定，重置只删除白名单内且归属匹配的卷。Copilot CLI（mai-code-2-flash）复验 `PASS`，18 项隔离回归、PostgreSQL 迁移与全量 2,413 项、前端检查和 Chromium 冒烟通过。两次真实重置分别 45 秒和 42 秒，普通 `down` 保留卷，常驻 5173 HTTP 200。见 [T-205 第 15 轮记录](./tasks/T-205-bc-partner-ops-org.md#第-15-轮)。

- 对外演示讲稿与截图包已完成并合入 `main@f2c363a`。派单 154 返修统一使用「指标总览」，同步更新图片说明、截图文件名（`metrics-overview.png` / `metrics-disclosure.png`）和材料索引，并简化计数机制的口播；冒烟截图导出与终端输出同步更名。派单 156 二跑复验 `PASS`（Copilot CLI mai-code-2-flash，对象 `d27bc3a`）：152-01、154-01 均已修复，对外五文件无内部编号残留，未启动隔离栈。用合成数据实跑真实服务与 Chromium，使用率 50.0%（1/2），续保和转化各以 N/A 显示并披露三项缺源。交付 [10 分钟讲稿与两张截图](./demo/toa-metrics/README.md#对外演示材料)。见 [T-205 第 22 轮记录](./tasks/T-205-bc-partner-ops-org.md#第-22-轮)。

### T-204/BC-02-C ToA 控制台挂载与机构映射（2026-12-12，待验收）

- 管理层级 L1 按租户启停已注册的 `toa` 应用。管理层级 L2 使用 `toa:view` 和 `toa:edit` 查看入口和写入绑定。机构 Bearer 采用租户 KMS 信封加密，下线事务同时清除模块绑定。L1 审计保留挂载元数据，机构绑定仅写入 L2 租户审计。
- 三条 08-D 查询用当前租户的机构与凭证发起。隔离环境实连 ToA `b95078a` 三项查询均返回 200，越界团队与错配令牌被拒。T-205 页面及 JA-06 对账依赖其各自验收。
- 迁移升降级和 schema 检查通过，PostgreSQL 全量 2,413 项、定向回归 83 项通过。Ruff、前端类型检查、lint、构建、i18n 和 renderer 通过。Chrome 复核平台页和租户页三种视口、200% 缩放及保存、权限和卸载流程。既有 `App.css` 全局字号检查仍报 5 处。隔离栈关闭后常驻 5173 返回 200。见 [BC-02-C 完成记录](./tasks/T-204-bc-app-registration.md#bc-02-c-完成记录)。

### B-rest-2 ZhiDeck 环境变量与浏览器状态迁移（2026-12-11，待验收）

- 五个运行时变量切换为 `ZHIDECK_*` 并回退旧名。已鉴权的旧 Cookie 对沿用原会话及剩余有效期迁移，控制台偏好和 Widget/H5 访客存储按读取迁移。数据库配置、历史数据和既有迁移文件沿用原值。
- PostgreSQL 迁移与 schema 检查 4 项、后端全量 2,386 项、网关 21 项、Open API / H5 42 项通过。前端类型检查、lint、构建及三个视口旧登录态续接通过。遗留包括既有前端样式警告和 Rust 设备 mTLS 忽略项。详见 [任务记录](./tasks/B-rest-2-zhideck-browser-state.md#完成记录)。

### B-rest-1 ZhiDeck 标识改名（2026-12-11，待验收）

- 2026-12-12 异构验收 115 通过。Copilot CLI / mai-code-2-flash 在 `8de42e3` 完成只读核查，findings 为无。GHCR 镜像实际拉取、桌面签名打包和真实移动浏览器行为本轮未验证。参见 [验收记录](./tasks/B-rest-1-zhideck-identifiers.md#第-3-轮)。

- Web / Workbench 包、Tauri identity、镜像、Helm、指标和日志已更名。Webhook 四个旧请求头及 Widget 的旧全局名和选择器作为弃用别名兼容。Grafana 原 UID 在已有数据卷验证可继续访问。
- PostgreSQL 迁移四项和后端全量 2,381 项通过。Web / Workbench 构建、Rust 29 项、网关 21 项、Open API / H5 42 项、Widget 9 项通过。隔离环境收尾后常驻 5173 返回 HTTP 200。GHCR 默认标签的拉取权限待确认。参见 [任务完成记录](./tasks/B-rest-1-zhideck-identifiers.md#完成记录)。
- 2026-12-12 跟进验收 115。仓库原有 CI 未推送生产镜像，已在 `task/ghcr-default-images` 增加从 Helm values 读取 API、Worker、Web 默认引用的手动发布 workflow。actionlint、Helm 渲染比对、Ruff、PostgreSQL 迁移及 2,386 项全量测试、Web 类型检查和构建通过。待 Leo 核对包关联及可见性，合入后执行首次发布并复验实际拉取。参见 [GHCR 跟进记录](./tasks/B-rest-1-zhideck-identifiers.md#异构验收-115-的-ghcr-跟进)。
- 2026-12-12 异构验收 121 通过。Copilot CLI（mai-code-2-flash）评审 `3f3c878`，高危 0 项。静态校验确认发布仅可从 `zhip85/ZhiDeck` 的 `main` 手动运行，三份默认镜像与 Helm 引用一致。本轮未运行发布，待 Leo 操作及部署身份拉取复验。

### B-1 ZhiDeck Python 包改名（2026-12-10，收尾验证待验收）

- 已复核 `zhideck` 包、导入与启动入口。Ruff、前端 tsc/lint/build/i18n、Compose 配置及 PostgreSQL 迁移与 schema 检查通过。后端分组复验 2,375/2,375 项通过，含独立原样运行的年度查询 P95 用例。此前单进程全量每轮有 1 项年度概览 P95 超阈值。
- 隔离网关 E2E 标记「未验（环境）」。改名分支和未改名 `origin/main` 对照均为 LiteLLM 因 Docker 虚拟机全局 OOM 退出 137，首项均报 `ConnectError`，通过 0 项。改名变更仅在任务分支本地提交。参见 [B-1 完成情况](./tasks/B-1-zhideck-python-package.md#完成情况)。

### B-1 ZhiDeck Python 包改名（2026-12-10，阻塞）

- 包目录及调用入口已在 `task/rename-zhideck-package` 工作区改为 `zhideck`。Ruff、前端 tsc/lint/build 和 i18n、PostgreSQL 迁移升降级及 schema 检查通过。
- 隔离网关 e2e 首项连通性检查失败，LiteLLM 容器退出。后端全量在 111 项通过时中止。本轮未提交。参见 [B-1 完成记录](./tasks/B-1-zhideck-python-package.md#完成记录)。

### T-203／BC-01-C 管理界面与审计隔离（2026-12-08，待验收）

- 140b 从 `c4edce5` 续跑，验证租户管理、设备许可、Workbench 授权策略、组织角色和分层审计。45 条平台 GET、25 个 L1 页面或页签、153 条浏览器 API 响应的标记串均为零。L2 策略、角色和租户审计经浏览器实跑。
- 097b 同口径三组共 172 项通过。隔离 PostgreSQL 迁移升、降、再升通过。容器内顺序全量因资源限制退出 137，宿主机分组运行同一清单并复验唯一失败的守卫清单用例，2,375 项均有通过证据。Ruff、容器 tsc／lint／build、i18n 与 renderer 通过。全局字号检查保留五处基线报错。见 [T-203 完成记录](./tasks/T-203-bc-three-tier-management.md#bc-01-c-完成记录140b2026-12-08)。

### T-197 / WP-01 M2-01 返修（141b，2026-12-08，待复验）

- 门户主会话批准后续跑遇到 provider 错误或 relay 超时，可恢复该运行的原输入并在原会话主动重发。有新草稿时可手动加入原输入。重新进入会话时，通过历史响应中的 `pending_confirmation.user_message_id` 恢复对应运行已保存的用户消息。
- 前端原生 tsc、lint、build 通过，门户聊天回归 9/9，Chrome 检查 4/4。Ruff 检查及后端门户聊天测试 42/42 通过。容器内前端检查和 PostgreSQL 全量测试进程被系统终止；迁移链通过。网关连通性与真实 provider 仍待验证。见 [T-197 的 141b 完成记录](./tasks/T-197-wp-main-conversation.md#完成记录141b2026-12-08)。

### T-197 / WP-01 M2 返修（2026-12-08，待复验）

- 门户主会话收到 provider 错误或 SSE relay 超时后恢复原输入，首条消息切换会话路由时也保留草稿。编辑后可在同一会话主动重发，网络中断仍可同键重放。
- 容器内 tsc、lint、build 通过，前端定向测试 4/4，Chrome 检查 4 组，门户后端定向测试 5/5。PostgreSQL 迁移链通过，全量尚未取得完成结论。LiteLLM 因 OOM 重启，网关联验未通过连通性检查。详情见 [T-197 完成记录](./tasks/T-197-wp-main-conversation.md#完成记录1292026-12-08)。

### T-197 员工门户主会话改造（2026-12-07，待验收）

- WP-01-P 由 Leo 于 2026-12-07 确认。主会话接入简报、跨端派活、执行汇报、旁聊、任务和确认入口。旧搜索页跳回主会话，搜索移至侧栏。会话、项目、应用、个人设置与外壳沿用 WP-01-P 清单。
- 能力卡由服务端排序，FX-WP-CARD-1 返回并渲染 C2「需派本地」、C1「云端可跑」。生产推荐与晨间简报数据源待产品确认。兼容会话使用原 session_id 与冻结版本，SSE 重试复用 SV-02 幂等键。无迁移。
- Ruff、前端 tsc／lint／build、i18n 和渲染检查通过。后端 088 基线 112 项通过，新增 5 项通过，5 项 PostgreSQL 跳过。既有全局样式检查的五处报错及其余证据见 [T-197 完成记录](./tasks/T-197-wp-main-conversation.md#完成记录1132026-12-07)。沙箱未验 PostgreSQL 全量、真实设备、浏览器与真实引擎联验。

### T-188/SV-01 与 T-187/SV-02（2026-12-05 验收通过，已合入 main 并推送）

- 依据 055 / 059 复验结论合入两个服务端子交付物，迁移链为 `0099_mcp_stdio` → `0100_device_tasks` → `0101_cross_end_session`。设备事件路由的安全清单检查要求 `current_device` 鉴权依赖，仍由服务查询核对任务的租户和目标设备。
- 合入检查：PostgreSQL 迁移升级、`alembic check`、降级至 base、重新升级及后端全量 2198 项通过。Ruff 0.14.0、前端 TypeScript / Lint / 构建、LiteLLM 网关端到端访问检查通过；前端 Lint 有 12 条警告。网关使用隔离环境和真实本地 LiteLLM，未调用模型供应商。
- 遗留：真实设备、WB-02 / WB-03 客户端及 JA-01 / JA-02 / JA-03 联验由各自交付物跟进。

### T-204/BC-02-A 返修记录（2026-12-05，对应 055 复验 A03/A04/A05）

- A03：轮换后旧凭证立即被拒，去掉宽限期，带 `grace_minutes` 的请求 422；A04：`lower(name)` 数据库唯一索引，并发创建与改名得 409；A05：迁移改 `0104_app_registry` 接在 `0103_devices` 之后。详见 [T-204 第 2 轮](./tasks/T-204-bc-app-registration.md)。
- 验证：ruff 通过；`test_app_registry` 39 项通过；PostgreSQL 17 上升降级与 `alembic check` 通过。

### T-204/BC-02-A 应用条目与凭证（2026-12-05 复验通过，已合入 main 并推送）

- 合并提交为 `d5d30c8`。实现平台侧应用条目（注册、编辑、下线）与应用凭证（签发、轮换、吊销，绑定应用 / 租户 / 渠道，只存哈希），以及按 PLAN 3.5 的逐调用绑定校验接口 `POST /app-calls/verify`；应用下线级联吊销凭证；全部写操作有审计。迁移 `0104_app_registry` 接在 `0103_devices` 之后。
- 验证：`tests/test_app_registry.py` 36 项通过（新增 19 项）；受影响的 14 个模块在一次性 PostgreSQL 17 上共 232 项通过、0 失败；迁移升级 → `alembic check` → 降级 → 再升级通过；`ruff check .` 通过。
- 未连真实第三方引擎。遗留：无租户侧权限点与前端（BC-02-C）；命名空间、计量审计账户、数据边界声明未做（BC-02-B）；接口路径与请求头待与 合作应用 仓对齐；全量 `test-postgres.sh` 未跑。

### T-203/BC-01-B 有效策略、吊销与离线快照（2026-12-06，096b Copilot 验收通过高危 0，097a 已合入 main）

- 分支 `task/T-203-bc01b-final`（基线 main `ad516e2`）已接入三层授权、任务下发复核、成员及设备吊销级联和离线快照签发及撤销。迁移链为 `0104_app_registry` → `0105_workbench_policy`，单头，升降级与 `alembic check` 在 PostgreSQL 上通过。离线执行在产品确认动作范围前关闭。
- 验证（096a 收口，2026-12-06）：`test-postgres.sh` 全量 2345 项通过（0 失败、0 错误），Ruff 0.14.0 通过。收口时修正 3 处第 1 轮引入的问题（冗余唯一约束、撤销列表查询报错、一条用例预期），详见 [T-203 BC-01-B 第 2 轮](./tasks/T-203-bc-three-tier-management.md#完成情况)。
- 未连真实第三方引擎。遗留：产品待确认项 P-01a/b、P-02、P-03 与可离线动作范围；真实设备与客户端侧联验归 WB-01 / WB-04-A / JA-04；AC-BC01B-1/2/3 待验收。

### T-203/BC-01-A 返修记录（2026-12-05，对应 055 复验 A01/A02/A05）

- A01：握手只认反向代理转发的双向 TLS 客户端证书（请求头 + 代理令牌），不再接收请求体里的证书；A02：签发同事务登记任务通道设备，握手后才发通道令牌，吊销同事务吊销通道、取消排队任务、撤销确认；A05：迁移改 `0103_devices` 接在 `0102_workbench_release` 之后。详见 [T-203 BC-01-A 第 2 轮](./tasks/T-203-bc-three-tier-management.md)。
- 验证：ruff 通过；`test_devices` 34 项通过；相邻五个模块通过。Caddy 双向 TLS 配置未在真实 Caddy 上验证。

### T-203/BC-01-A 设备许可与签发（2026-12-05 服务端收口关闭，已合入 main 并推送）

- 合并提交为 `a296fc3`。实现设备许可额度、按租户的设备 CA 与证书签发 / 吊销、握手校验及审计；新增权限 `devices:view/manage`，仅 `tenant_admin`，**待产品确认**。迁移 `0103_devices`（原 0100_devices，接在 0102_workbench_release 之后）。
- 验证：`tests/test_devices.py` 12 项通过；一次性 PostgreSQL 17 上迁移升级 → `alembic check` → 降级 → 再升级通过；`ruff check .` 通过。受影响的 13 个测试模块在一次性 PostgreSQL 17 容器里共 264 项通过、0 失败（含 `test_devices` 12 项）。
- 初版验证未连真实第三方引擎，当时吊销只在握手生效，任务令牌 401 与 P-01a/b 测量归 BC-01-B / WB-01；无 CRL / OCSP 与证书续期；真正的 mTLS 终止需部署侧配合；无前端界面（BC-01-C）；全量 `test-postgres.sh` 未跑。
- BC-01-A 第 3 轮返修（059 A01/A02）：设备域新增 `POST /devices/login`，握手改认登录票据，不再依赖门户会话与 CSRF Cookie；握手与吊销共用租户锁并对证书行、通道行加行锁，吊销提交后握手必被拒。PostgreSQL 并发用例与 M3/M6 服务端计时证据（P-01a ≤ 5 秒，实测 0.015～0.039 秒）已补；真实 Caddy 联调、P-01b 客户端停用仍未做。
- BC-01-A 第 4 轮返修（064 A02）：新增 M3 用例，吊销提交后旧令牌访问设备令牌可达的全部路由（heartbeat、tasks/pending、events、/channel）均 401；在线通道被吊销关闭时写 `device_task.channel_closed` 审计，含吊销时间、关闭时间与 `stop_seconds`（SQLite 约 0.011 至 0.015 秒，P-01a ≤ 5 秒）。P-01b 客户端停用计时归 WB-01，未覆盖；后端无独立「配置拉取」接口。受影响模块 186 项通过（含 PostgreSQL 并发），ruff 通过。
- BC-01-A 第 5 轮（2026-12-05，已关闭（服务端收口））：A02 连续两轮验收未过（064、067）触发熔断，Leo 决定 BC-01-A 按服务端收口关闭，不是验收通过。066 服务端已修（M3 旧令牌 4 处被拒；M6 通道 4401 关闭并写审计，stop_seconds ≤ 5 秒）；067 剩 A02-1/2/3 为客户端侧证据项，连同 P-01b 客户端侧一并转入 WB-01（T-186「转入待办」），只登记未实现。仅文档变更，未改代码，未跑测试。

### T-203/BC-01-E-MVP 返修记录（2026-12-05，对应 052 验收 F05/F06）

- F05：`/api/v1/workbench/version-check` 属员工 Workbench 启动调用，登记到员工可访问前缀（平台发布管理接口仍只对平台管理员开放），并补员工访问回归。F06：迁移改为 `0102_workbench_release`，接在 `0101_cross_end_session` 之后；三个分支合入后的预期链为 `0099_mcp_stdio → 0100_device_tasks → 0101_cross_end_session → 0102_workbench_release`，单头 `0102_workbench_release`。
- 验证：ruff 通过；`test_workbench_release` 8、`test_employee_role` 14、`test_device_tasks` 24、`test_device_tasks_postgres` 4、`test_cross_end` 24 项通过；PostgreSQL 上 `alembic check` 无差异。

### T-203/BC-01-E-MVP 发布首包与最低版本配置（2026-12-05 复验通过，已合入 main 并推送）

- 合并提交为 `c4df2de`。新增平台管理员接口：登记 Workbench 发布版本、设置最低版本（须为已登记版本，row_version 乐观锁）、查询握手记录；新增已登录租户成员的版本检查接口 `POST /api/v1/workbench/version-check`，低于最低版本返回 `upgrade_required` 及下载地址，等于或高于放行，未配置最低版本不拦截。
- 版本号仅接受 x.y.z，按数值比较（1.10.0 大于 1.9.0）。每次检查写一条握手记录；登记版本与修改最低版本写平台审计，最低版本审计含新旧值。
- 迁移 `0102_workbench_release`（3 张表）；SQLite 上升级、降级、再升级通过，与模型比对无差异。
- 验证：`tests/test_workbench_release.py` 8 项通过（AC-BC01E-1、校验失败、401/403、无 CSRF、乐观锁冲突、跨租户）。ruff 0.14.0 首次发现 2 处 I001 导入排序，已修复；复跑 `ruff check .` 通过，8 项定向测试重跑通过。ruff 与测试均在一次性容器（beework-api 镜像，只读挂载 backend）内运行，未碰主栈。
- 未验证：PostgreSQL 全量套件与 `test-postgres.sh` 未跑（由批量验收统一跑）；未连真实第三方引擎。
- BC-01-E-V1 灰度范围、WB-01 强制升级页和 REL-01 发布流程由各自交付物跟进。

### T-187/SV-02 返修记录（2026-12-05，对应 052 验收 F02/F03/F04/F06）

- F02：任务归属与动作绑定以 `device_tasks` 为唯一权威，无记录不再放行，确认与凭证核对设备、尝试、动作摘要、确认级别和任务状态。F03：SV-01 的状态审计同事务关联到任务，客户端只能补报 `task_executed`。F04：幂等键在运行时同事务置 accepted，中断后可补全回复，不再十分钟后重发。F06：迁移改为 `0101_cross_end_session`，接在 `0100_device_tasks` 之后，PostgreSQL 上单头、`alembic check` 无差异。
- 验证：ruff 通过；`test_cross_end` 24、`test_employee_role` 13、`test_device_tasks` 24、`test_device_tasks_postgres` 4、`test_worker` 18 项通过；`test_portal_chat` 仅既有失败 `test_streaming_relays_start_delta_and_done`。详见 [T-187 完成情况第 3 轮](./tasks/T-187-wb-assistant-conversation.md#完成情况)。

### T-187/SV-02 服务端会话、确认与审计关联（2026-12-04 开发记录）

- 新增跨端会话、确认与任务审计关联：`/api/v1/cross-end` 复用 T-143 的门户会话（session_id 即会话 id、按 seq 定序，`client_message_id` 幂等发送）；确认状态单一来源（同一 confirmation_id 只接受第一个终态决策，批准后的记录即确认凭证，绑定租户、用户、设备、task_id、attempt、动作摘要与有效期）；撤权（成员停用、移除）同事务撤销确认；按 task_id 合并任务审计。他人会话 403、跨租户 404。
- 迁移 `0101_cross_end_session`(原 0100,已按 052 F06 改号接在 0100_device_tasks 之后)可升降级，`alembic check` 无差异（独立一次性 PostgreSQL 容器）。Ruff 通过；`test_cross_end` 20 项，回归 `test_employee_role`、`test_open_api`、`test_tenant_auth` 76 项通过。未跑后端全量与前端检查。main 上 `test_portal_chat` 的 `test_streaming_relays_start_delta_and_done` 为既有失败（修复在计划分支 `2861118`）。
- 离线可验签凭证归 BC-01-B / WB-04-A，JA-02 联验由对应交付物跟进。详见 [T-187 完成情况第 2 轮](./tasks/T-187-wb-assistant-conversation.md#完成情况)。
- 已通过 `2071b85` 合入 main 并推送。

### T-188/SV-01 服务端跨端任务协议（2026-12-04 开发记录）

- 新增跨端任务协议服务端：任务提交（幂等、指定唯一目标设备）、11 态状态机（版本 1）、WebSocket / HTTP 下发、设备结果协议（按任务 + 尝试 + seq 去重、冲突终态只留一个、事务提交后才 ACK）、离线排队与 72 小时过期（定时作业 `device_tasks.expire`）、设备撤销与令牌轮换。每次状态变化同事务写审计；门户接口走租户成员权限与 CSRF，他人与跨租户返回 404，设备令牌失效返回 401。
- 迁移 `0100_device_tasks` 可升降级，`alembic check` 无差异。Ruff 通过；`test_device_tasks` 21 项、`test_worker` 18 项、PostgreSQL `test_device_tasks_postgres` 4 项通过。未跑后端全量与前端检查。
- 开发阶段未连真实设备端，JA-01 / JA-03 联验由对应交付物跟进；队列有效期 72 小时待产品确认（P-04）。详见 [T-188 完成情况第 2 轮](./tasks/T-188-wb-task-center-dispatch.md#完成情况)。
- 2026-12-05 返修（052 验收 F01、F05、F06）：已打开的设备 WebSocket 在设备主人成员停用后，下发与回传入口重新核对授权并断开（F01）；员工端路由登记 `/api/v1/device-tasks` 并补员工访问用例，权限扫描器跳过 WebSocket 路由（F05）；迁移保持 `0100_device_tasks` 继承 `0099_mcp_stdio`，单头（F06）。四个定向模块共 59 项通过，Ruff 通过。详见任务文件第 3 轮。
- 已通过 `2071b85` 合入 main 并推送。

### 默认企业 AI / 门户体验职责整合（2026-11-30，已实现待验收）

- 默认企业 AI 统一负责入口模式、兼容智能体与 AI 行为；门户体验只管理工作空间和员工功能，消除重复编辑入口。新增 `legacy_assistant_id` 随既有 JSON 草稿与发布 / 回滚版本维护，旧数据兼容读取，门户体验省略旧字段不会重置。无迁移。
- 69 项门户专项、新增整合测试与 2008 项 PostgreSQL 全量通过（907.417s，含迁移升降级 / check）；前端、网关和设计规范验证的最终结果及边界见 [整合验证记录](./qa/portal-settings-consolidation-2026-11-30/README.md) 与 checks.json。网关环境失败、并行 members 字典差异和原有 style 检查失败没有记为通过；测试租户已恢复 active，临时验收 API 进程已清理。
- 本轮改动提交在 `fix/platform-ai-settings-ui`，未合入 / 推送；保留其他 Agent 同一工作树的改动。以下为此前阶段记录。

### 企业 AI 资源分类选择（2026-11-30）

- 将企业资源类型下拉改为全部 / 知识库 / 业务智能体 / 技能与工具 / 流程五组分类按钮。技能与工具合并 Skill、API、MCP；流程合并 Dify workflow / chatflow，仍保留单项真实类型显示。
- 分类显示草稿已选择 / 当前可用数量（失效但已选择的资源仍算选择，说明中明确口径）；搜索、分类、仅看已选择组合过滤，支持空结果提示与清除筛选。筛选仅影响展示，bindings 草稿与员工 ACL 数据保持独立，不新增批量授权或自动保存。失效引用移除提示不受筛选隐藏。
- 实际 Web 容器类型、Lint、中英文及构建检查通过，保留原有 Lint / chunk 提示；`git diff --check` 通过。本轮未做浏览器交互复验，未提交企业授权或设置，未合入 main / 推送。

### 平台与企业默认 AI 编辑器统一（2026-11-30）

- 继续使用同一个 `BuiltinAgentPanel` 与 `PortalResourcesPanel`，删除门户页签内对共用编辑器的字号、列宽、卡片、标题、图标、字段间距等专属覆盖，直接采用 SaaS 默认企业 AI 的基础样式；预览、历史、保存草稿与发布栏继续由同一组件提供。限制门户体验 legend 样式作用域，避免影响共用编辑器。
- 企业端仅保留领域差异：模式选择、逐字段继承 / 自定义、企业追加要求、真实草稿测试和员工资源 ACL；平台端保留基础提示词与全局资源策略。后端 API、权限、发布与继承规则不变。未把企业权限提升为平台权限，未保存或发布任何配置。
- 未合入 main / 推送；验证结果见本轮回复。当前三个企业页签结构和此前 SaaS 页面 UI 改动均保留。

### 默认企业 AI 字段继承控件（2026-11-30）

- 将各字段的原始复选框替换为字段标题右侧“继承平台 / 自定义”分段按钮；来源选择使用有标签的 group 与 aria-pressed，编辑器通过唯一 ID 关联字段标签。继承值显示浅灰只读，自定义后可编辑，仍按原有删除草稿键 / 写入键规则处理，无新增 API 或配置写入。
- 实际 Web 容器类型、Lint、中英文及构建通过，`git diff --check` 通过。Chrome 在进入页面时返回窗口被用户切换，本轮新控件目视与交互未完成；未保存平台或企业配置，未合入 / 推送。

### 门户设置按三张设计截图调整（2026-11-30，开发完成，待新版目视复验）

- 延续 `fix/platform-ai-settings-ui` 未提交改动：将长页分区导航改为默认企业 AI / 企业资源授权 / 门户体验三个真实页签；用 hidden 保留面板挂载，切换不丢草稿；页签支持左右方向键、Home / End，关联 tabpanel。
- 顶部概览读取当前保存的门户名称、新建应用默认范围、实际可用资源数量及默认 AI 发布记录。没有复制截图固定的资源数、更新时间或发布状态；资源徽章明确为草稿选择数，不等同于员工已获授权。
- AI / 资源的预览、保存草稿、发布按钮移到各自独立操作栏，保持原 API / 并发版本 / 禁用条件与权限；测试草稿折叠显示。资源列表增加本地搜索与类型筛选、资源图标及状态、当前员工范围摘要，独立 ACL 保存保持即时生效。门户体验延续卡片布局与独立保存。
- 类型、Lint、中英文检查与构建通过；新增布局第一次实际 Web 容器检查通过，收尾本机检查通过，原有 Lint / chunk 提示保持。无后端或迁移改动，未提交任何设置或改变资源授权。
- 本轮浏览器只到本地登录与工作区，Chrome 多次返回窗口被手动切换，随后已转到平台租户页面，因此停止操作，没有把上一版的目视结论用于本版。三个页签 / 搜索筛选 / 草稿保持及手机布局尚待实际浏览器复验。未合入 main、未推送。

### 企业 AI 门户设置视觉优化（2026-11-30）

- 在 `fix/platform-ai-settings-ui` 延续 SaaS 两页改进：增加默认 AI / 企业资源 / 门户体验分区导航；品牌、导航、会话、个人设置与下架历史采用卡片网格，功能开关统一呈现，门户体验独立底部保存栏明确保存范围。隐藏尚未实现的禁用预览占位按钮，保留所有真实 API 和权限逻辑；保存期间禁止继续编辑基础设置。窄屏样式切为单栏。
- 本机类型 / 构建、Lint、中英文 key 检查通过；Chrome 已实际打开本企业门户设置，验证导航跳转、卡片和开关、开关改变后未保存提示与保存按钮启用、恢复原值后按钮禁用。没有保存或发布企业配置。目视发现固定顶栏遮挡锚点标题，已将定位间距修正为 96px。
- 尚未实测手机视口与英文页面；发布 / 回滚业务流程未在本轮重跑。未合入 main、未推送；此前 SaaS 两页的待目视验证边界不变。

### SaaS AI 设置页面视觉优化（2026-11-30，开发完成，待目视复验）

- 分支 `fix/platform-ai-settings-ui`：AI 生成标识采用配置 / 即时效果双栏，分别展示气泡角标、页脚和 IM 前缀；统一保存状态、字段间距、说明与图标。默认企业 AI 增加生效摘要、平台版本标识、紧凑字段网格与折叠历史；资源类型采用选择卡片，运行上限与发布操作独立分区。同步修正标识页面包屑。沿用深绿 / 暖金与现有字体、字号 token，窄屏切为单栏。
- 改动仅前端呈现与中英文文案；API、权限、草稿 / 发布 / 回滚调用方式未调整，无迁移、未调用第三方引擎，也未发布或保存平台配置。两个共用面板的视觉改进同时应用于企业端。
- 实际 Web 容器 `npx tsc -b && npm run lint && npm run i18n:check && npm run build` 通过；lint 仍有原有 9 条警告，构建有原有 chunk 提示。`style:check` 仍报 main 已存在的 5 处非 token 字号，本轮新增样式均使用字号 token；未改动无关页面。
- 浏览器目视与交互复验未完成：原生 Chrome 两次返回用户正在切换窗口，独立应用内浏览器返回 host unavailable。已停止浏览器操作；不把构建通过记为页面目视验收。未合入 main、未推送。

### T-184 合入 main（2026-11-30）

- 保留 main 上已完成的 T-178，业务代码自动合并，仅进度文档冲突手动保留双方记录。
- UTC / 本机 Valkey 环境下 FAQ + T-184 相关 146 项回归通过（71.185s），Ruff 0.14.0 和前端类型 / 构建通过。初始非 UTC / 沙箱网络受限的测试尝试已中止，未计为通过；未重复整套全量门禁，原验收边界保持不变。
- 合并回归日志 `local-artifacts/t184-main-integration-utc.log`，前端日志 `local-artifacts/t184-main-frontend.log`。推送状态以 Git 远程核对为准。

### T-184 独立验收（2026-11-30，已完成，已合入本地 main）

- 验收 `7c76057`，独立 108 项相关 / 4 项 PostgreSQL 回归通过，两个 P2 未再复现；核对已有同代码 1999 项全量、迁移及其他门禁日志哈希一致，本轮未重跑全量。
- 新真实 Dify FAQ / 智能体委派 / 员工组织隔离经接口及 Chrome 验证，Langfuse 与租户用量一致；既有真实审批成功和撤权失败已从接口复核。
- 外部延迟接口被地址校验阻止，未计为实际审批超时通过；该修复由受控执行器回归覆盖。测试插件已软删除，资源 / 策略配置保持原值。任务 / 看板已同步，已合入本地 main；推送状态以 Git 远程核对结果为准。详见 [独立验收记录](./qa/t184-acceptance-2026-11-30/README.md)。以下均为历史阶段记录。

### T-184 Code review P2 修复（2026-11-30，已完成待复审）

- 修复审批后执行缺少平台超时上限，以及多知识库包装器改变 FAQ 全局优先级；补齐超时错误记录与会话反馈。
- 新增 8 项针对性回归，相关 108 项、Ruff、前端和网关 e2e 通过；独占 PostgreSQL 迁移升降级 / check 及 1999 项完整门禁通过（1036.248s）；验证边界及日志见 [修复记录](./qa/t184-review-fix-2026-11-30/README.md)。以下为修复前的开发验证记录。

### T-184 企业资源授权与能力调度（2026-11-29，开发完成待验收）

- 分支 `task/T-184-portal-capabilities`，独立工作树 `local-artifacts/beework-t184`，基于已验收 T-183 的 main `e4fe229`；未改动其他 Agent 的 T-178 工作树。
- 已实现平台策略、企业版本化资源发布、独立员工组织 ACL、冻结资源 / 版本与即时撤权；既有候选召回、知识检索、工具 / 重试、委派、审批后执行均校验当前权限交集，根与叶共享调用预算。
- 已在隔离库真实连通 LiteLLM / Dify / HTTPS API / Langfuse，模型触发工具和业务智能体成功，真实引用可核对，审批执行成功与审批中撤权拒绝均通过。Chrome 已验证发布、两个员工组织范围、引用、审批反馈与即时撤权；数据库复核无前端本地状态替代持久化。
- Ruff、前端 tsc / lint / i18n / build、完整 gateway e2e 已通过；PostgreSQL 迁移升降级 / check、并发与不可变版本保护及 1991 项全量回归通过（717.552s），25 项专项通过。共享 PostgreSQL 两轮仅已有仪表盘性能项超限，main 对照同样超限；独占实例首轮为 518.3ms，其他并行测试结束后在单独窗口完整门禁通过，未改代码或性能门槛。此为开发自测，待独立验收。详细证据见 [T-184 验证记录](./qa/t184-2026-11-29/README.md)。

### T-178 FAQ 批量导入降级实现（2026-11-29，已完成（有条件），已合入并推送 main）

- 分支 `task/T-178-faq-segments`，已合入并推送 main。真实 Dify Cloud 片段接口返回 403（需付费套餐），按任务规格降级：保留“一条 FAQ = 一个 Dify 文档”，不做片段 ID 迁移、命中映射变更或前端改动。
- 发布式 CSV 导入改为按 50 条入队可续跑短任务（1000 行最多 20 个，避免 Worker 15 分钟锁租约），每块 3 路并发；订阅限流按 1/2/4/8 秒退避，非限流永久错误直接置为 `dead`；单次导入上限从 500 提高到 1000。
- 验证：Ruff、FAQ 专项 38 项、前端类型 / lint / i18n / 构建、真实 Dify 临时知识库 6 条导入与检索命中均通过；后端全量 PostgreSQL 回归 1967 项中 1966 项一次通过，唯一失败的既有 dashboard 性能用例在机器空闲后复跑通过（overview P95 389.6 ms / report 71.5 ms），全量门禁视为通过。

### T-183 最终独立验收（2026-11-29，已完成，已合入本地 main）

- 验收对象 cd52397，无业务代码变更；两个 P2 的接口与真实 Chrome 页面已复验：历史默认对话在隐藏下架历史策略下可读、只读保护有效；平台 / 企业预览展示前后值及来源，停用模型中英文报错并禁止发布。测试夹具与原草稿 / 历史策略均已恢复。
- 独立库 beework_t183_accept_20261129：升级 / schema check / 降级 base / 再升级、1949 项后端测试通过（989.182s）；Ruff、前端 tsc / lint / i18n / renderer / build 与完整网关 e2e 通过。
- 真实 Gemini 内置门户运行 77968e31-7023-4dcf-9b46-9086ed2f25f1 成功，55 / 18 Token 归正确租户，网关异步同步得到 1 条 UsageFact；Langfuse 13 observations。浏览器新对话 4b78e20c-dffe-437e-a78e-14c297910f8d 收到真实回复。
- 看板与任务文件同步已完成；详细证据 docs/qa/t183-2026-11-29。本轮已合入本地 main，尚未推送，未做生产服务器验收；以下开发 / 未通过记录均为历史。

- 合入集成：保留 T-180 / T-182 主线变更，新增空合并迁移 0092_merge_portal_retrieval，单一 head；专用库升级 / check / 降级再升级及 120 项门户 / 知识检索 / 可观测性回归通过（198.655s），合并前端构建和 Ruff 通过。本地 main 已合入，未推送，未执行常规业务库升级。

### T-183 P2 修复（2026-11-27，待验收，历史记录）

- 两个 P2 已修复：旧默认历史不再套用下架隐藏规则；预览 / 发布共享可用性校验，预览展示前后有效值、来源和错误。
- 修复阶段观察到 54 项相关回归及前端 / Ruff 检查通过；续跑时专用容器、临时 Python 环境和日志已不存在，浏览器复验未完成，不宣称完整重新验收通过。详细记录见 T-183 任务末尾。

### T-183 独立验收（2026-11-27，未通过，历史记录）

- 对象 `e0d7c87`，本轮独立重跑 18 项专用回归通过；另外 2 项隔离诊断复现 2 个 P2：无新快照的旧默认会话被误按下架应用隐藏（列表消失 / 消息 404）；发布预览未检查模型可用性且缺少字段前后值，停用模型预览成功而发布 503。
- 任务退回开发中，待修复后复验。本轮只更新验收记录，未改业务代码、未合入 / 推送；历史 1945 项全量和浏览器验证是开发自测证据，不能代替本轮缺陷修复验收。
- 详细复现与定位见 [T-183 独立验收记录](./tasks/T-183-portal-builtin-agent.md)。

### T-183 内置企业 AI（2026-11-27，开发完成待验收，历史记录）

- 分支 `task/T-183-portal-builtin-agent`：平台默认 / 企业逐项覆盖、显式清空与恢复继承、草稿 / 发布 / 回滚及真实模型测试已接入；门户内置身份复用现有租户运行时，普通智能体入口和配额不包含该身份。兼容旧指定智能体，模式切换须发布。
- 新会话冻结配置与执行版本，续聊重查权限 / 模型 / 当前强制治理；无默认模型时明确未就绪，不自动授权知识或工具。新增 `0091_portal_builtin_agent`，含存量兼容回填与降级保护。
- 18 项专项回归（含 3 项 PostgreSQL）、Ruff、前端类型 / lint / 翻译 / renderer / 构建通过；早期 1937 项全量通过；最终 UTC 独立库迁移 / check / 降级再升级及 1945 项全量全部通过（806.057s）。真实 Gemini 验证新旧会话版本、配置继承及回滚；真实流式与 Langfuse 13 个 observation 回读通过，网关专项通过。
- 本机 Chrome 已实际验证平台草稿 / 预览 / 发布、企业覆盖 / 恢复继承 / 回滚、真实草稿测试及门户 Gemini 问答；中英和 400px 布局已检查，修复平台面包屑标题。浏览器发布平台版本 5 后，刷新旧会话续聊保持旧提示词，新会话出现 BROWSER-V5，确认版本冻结与持久化。
- 收尾 1944 项出现 1 项已修正测试预期、4 项 main 也可复现的本机日期 / UTC 边界失败；UTC 复验 23 项通过，最终 UTC 完整门禁 1945 项全部通过。详细证据见 T-183 实施记录；尚未合入或推送。

### T-182 最终验收（2026-11-29，已完成）

- main `8b76bf4` 已包含 Worker 空响应修复及历史验收证据。本轮定位并恢复本地既有代理：LiteLLM 到 host.docker.internal:7890 不可达，启动既有 FlClash 后恢复；没有改模型、密钥、阈值或 .env。
- 最终真实评测 b43c8c03-f180-46be-aefc-93c0e1413f1b：同四条快照 4/4、100%、95% gate ok；正常 / 四进程压力分类 1.98130 / 1.23425 秒，均一次调用成功、无后台残留。恢复前 25% 的失败证据保留。
- BeeWork 路径 A 页面及 Langfuse 树 / 原始 observations 已对应，完整网关必检（临时开启双人审批前提）通过且清理；23 + 27 项独立回归、同代码 1940 项全量及迁移 / schema check、前端检查均有记录。本轮仅服务恢复和文档，无产品代码变更。
- T-182 解除阻塞、验收通过；最终证据见 docs/qa/t182-2026-11-29 及任务末尾。当前本地网关运行依赖宿主机代理；最终验收文档已合入本地 main，尚未推送。

### 门户内置企业 AI 规划（2026-11-26，待开发）

- 用户确认稳定的门户内置 Agent，SaaS 提供默认、企业逐字段继承或覆盖；不再要求新租户先指定普通智能体。演进 PRD v1.3 第 24 章为本次新增需求基线。
- T-183：内置入口、通用对话、两级配置、草稿 / 测试 / 发布 / 回滚及存量兼容；T-184：企业资源显式授权、员工权限补齐和真实能力调度。此处为规划时快照，当前 T-183 状态见上方最新记录；按 T-183 → T-184 顺序，T-184 必须在 T-183 验收后认领。
- 旧默认智能体配置保留兼容模式；企业资源不默认授予，平台不获得客户会话或知识读取权限。

### 本地常规环境迁移补齐（2026-11-26）

- 平台租户列表 500：常规 API 已加载 T-100 模型，但常规库仍为 `0087_trace_usage`，缺少 `tenant_profiles.admin_phone`；此前完整验收使用独立数据库，未同步常规库。
- 已在常规 API 容器执行 `alembic upgrade 0089_merge_t100_trace`，保留数据，补齐联系人表、管理员手机号和迁移合并节点。其他 Agent 工作区存在未提交的 `0090_kb_retrieval_settings`，本次未执行该迁移、未改动其开发文件。
- 实际 HTTP 复验：本地平台登录、租户列表、分页目录及平台总览均返回 200。此次为运行环境修复，没有修改业务代码。

### 验收批次（2026-11-25）

- **范围**：看板“待验收”9 项中的 8 项。T-122 维持“部分待验收”，其余项已拆到 T-174。
- **结论**：T-009、T-175、T-176、T-177 通过，改为**已完成**；T-084、T-126、T-131、T-181 通过（有条件），改为**已完成（有条件）**；T-168 **未通过**，保留待验收。本批验收结束时的历史统计：已完成 52、已完成（有条件）32、待验收 1、部分待验收 1；不包含此后 T-100 的验收更新。
- **验证**：main `9752f1e` 上迁移升级 / `alembic check` / 降级 / 再升级通过，后端全量 **1,898 项**（1,894 通过、3 跳过；另 1 项为测试容器未挂载 `/docs/webhooks.md` 的既有环境问题，按 `/docs` 挂载后该单测通过）；前端 `tsc -b`、oxlint（9 条既有警告、0 错误）、`i18n:check`（31 个命名空间）、生产构建通过；T-084 的真实 Langfuse trace 用同一 Key 独立查询复核（13 个 observation 与页面一致）；T-181 审批相关 38 项在 main 上重跑通过。
- **T-168 遗留（需开发负责人 / 产品决策）**：① 分类器超时是硬编码 8 秒（`runtime/intent.py:36`，底层模型客户端 `runtime/llm.py:53` 同为 8 秒），是否改为平台 / 租户可配置或配专用小模型；② 分类失败（含网关 408 / 503）只记 `classifier_failed`、不重试，是否纳入 T-165 执行策略；③ 若生产同样出现，路径 A 命中率会被压低，需确认可接受的超时与降级行为。真实评测 3 条用例 2 条超时、准确率 66.7%；同网关 3 次探针为 5.86 / 56.75 / 33.53 秒，链路不稳定。
- **其他遗留**：T-084 的路径 A / B 能力、T-181 的 trace 互追溯、T-126 的 CI 首次实跑、T-131 的标识细则法务确认，均记录在各自任务文件的验收记录里。

### T-168 分类等待预算与重试（2026-11-25，历史开发记录）

开发负责人确认：总预算 15 秒、可重试失败重试 1 次、评测中失败仍计误路由且门禁默认只告警。按此实现（分支 `task/T-168-classifier-budget`）。

- `oc.intent.timeout_seconds`（默认 15，5–60）+ `INTENT_ATTEMPT_SECONDS = 12`；`LlmJsonClassifier` 在预算内最多尝试 2 次，超时 / 429 / 5xx 退避 300 ms 重试（剩余不足 2 秒不重试），其余错误直接走 L3；`build_intent_model` 的硬编码 8 秒改为按预算传入；评测与运行时共用。
- 前端“意图与路由”新增“判断最多等待”；门禁行为未改。
- 验证：`test_intent_engine` 27 项（新增 7 项预算与重试用例）、意图 / 运行时 / 评测 90 项、Ruff、前端类型与 lint / i18n / 生产构建通过；真实网关探针观察成功调用 1.4–9.7 秒，临时压低单次上限时可复现“超时 → 重试 → 第二次调用”。全量回归 1,898 项中仅 `test_api_spec` 的 5 秒时限断言在高负载下失败（6.63 秒），单独重跑 24 项通过，与本改动无关；3 项跳过。
- 后续状态：用户已决定关闭 T-168 代码范围并合入 main `0fee410`；真实 JEV 路由评测复跑（≥95%）、真实路径 A trace 及全量时序失败复核仍未完成，统一转 T-182 独立验收。

### T-181 进阶闭环（2026-11-24 开发；2026-11-25 验收通过（有条件））

- 分支 `task/T-181-hitl-feedback`：打通工具调用审批（HITL）结果向终端会话自动回写与状态通知。
- 实现：
  - 审批单元数据贯通：提交审批单时记录 `conversation_id`、`agent_name`、`tool_title`；`ToolContext` 新增 `conversation_id` 并在运行时全链路透传；
  - 审批通过与执行回写：Worker 真实执行工具后，自动向对应会话写入 `【操作已执行】`（含租户 PII 脱敏后的返回值）或 `【操作执行失败】` 消息，并唤醒会话更新 `last_active_at`；
  - 驳回/撤回/过期终端状态处理：`approvals.py` 抽象出 `approval_terminal_handler` 机制，在驳回（含管理员意见）、撤回或超时过期时，自动向会话写入 `【操作未获批准】` 或 `【操作已取消】` 消息；
  - 严格保持租户隔离与 PII 脱敏，防止跨租户越权写消息与敏感信息外泄。
- 验证：
  - 新增 5 项单元测试覆盖批准成功、驳回、撤回、执行异常及跨租户隔离（`test_tool_approval.py` 12 项全部通过）；
  - `test_approvals.py` 24 项全部通过；
  - 后端静态检查 `ruff check src tests` 通过（0 告警）；
  - 前端检查 `npx tsc -b && npm run lint && npm run build` 通过（0 错误）；
  - `./scripts/test-postgres.sh`：迁移升级、模型一致性检查、降级至 base、再升级至 head，全量 1881 项测试通过（0 失败，3 项跳过，耗时 1693s）。无新增迁移，未合入 main。

### T-100 验收通过（2026-11-25）

- main 整合验证：以 `e615135` 为基线保留 T-168 / T-181 更新，新增 `0089_merge_t100_trace` 合并迁移分支，保持单一 head。独立 PostgreSQL 完整升级 / 模型一致性 / 降级 base / 再升级及 **1920 项测试全部通过，0 跳过**；Ruff、前端类型 / lint / i18n / 构建通过（9 条既有 lint 警告）。

- 最新 Review 修复：禁止当前主管理员账单联系人混绑待转交邀请，重发校验收件邮箱并拦截旧错绑；特批请求固定当前订阅版本，避免隐式应用新套餐版本。资料 / 联系人 36 项、套餐 12 项，以及 Ruff、diff、前端类型 / lint / build 检查通过。修复已包含在提交 `0e0ada7`，并通过下述整合全量验证。

- 分支 `task/T-100-completion`，独立工作树；继续沿用既有租户管理入口。当前完整功能清单见 [任务规格的最终实现核对](./tasks/T-100-tenant-provisioning-detail.md#最终实现核对2026-11-25)。历史切片、Review 修复与合入记录保留在任务文件，以下内容取代此前逐切片“仍未完成”的当前状态描述。
- 创建：六步向导、企业 / 管理员与账单联系人 / 套餐期限 / 部署 / 初始化 / 确认，服务端标识可用性校验、开始日期与到期日计算、服务端套餐默认值、控制台与门户分别授权；提交后真实 Worker 开通并持久化检查点与双侧审计。
- 编辑：分区切换、待保存修改对比、资料与基本字段原子保存；不可变身份及迁移申请。主管理员转交、验证邮箱邀请、同一 / 独立账单管理员同步、联系人邀请重发及职责移除均走服务端，含版本校验、权限 / CSRF / 租户范围保护。
- 详情与列表：生命周期条和动作、页签直达、四组资料、真实点数 / 控制台席位 / 门户分配数 / 七天错误率 / 到期风险、分页只读操作记录；列表服务端分页、到期排序、状态计数与按 ID 进入详情 / 编辑。
- 订阅：套餐、两类席位、到期日与权益特批写入真实快照；降级按目标合同额度列出超出项后确认。额外点数不会重复叠加，特批可跨套餐保留和移除；正式合同、试用延期和订阅日期保持一致。账单角色仅有 `billing:view`，安全联系人参与审批负责人解析。
- 新增迁移：`0087_tenant_contacts`、`0088_tenant_admin_phone`。T-100 新组件文案进入中英字典；未修改真实密钥或 `.env`。
- 外部边界：T-101 以待处理操作记录承载迁移申请；T-102 未接账单；T-111 仅“不安装”；实际隔离仍共享。SSO、域名与 BYOK 接入不在本任务伪装为已可用；合同权益与实际外部接入明确区分。移除账单职责会回收没有其他职责的账单专用成员及其本租户密钥；主管理员、其他角色、全局用户和其他租户成员关系保留。
- 验证：`TEST_PYTHON=/tmp/beework-t100-validation/bin/python TEST_DB_NAME=beework_t100_native_final ./scripts/test-postgres.sh` 完整迁移升降级、模型一致性及 **1897 项全量通过，0 失败、0 跳过**；该 CPython 3.12 环境按项目锁定文件与哈希安装。最后的联系人回收 / 跨租户保留、日期及门户健康度增量另跑 **34 项，全部通过**，包含 PostgreSQL 历史回填和并发转交。前端类型 / lint / i18n / 构建通过，仅有 9 条既有警告；Ruff 和 diff 检查通过。较早容器缺少 docs/config 挂载的结果由本条覆盖。
- 浏览器端到端验收通过：六步向导创建 `T100 Browser Acceptance`，Worker 七个检查点全部完成；本地 Mailpit 收到 `t100-owner@example.com` 邀请，用户设置密码并提交后进入对应租户，个人资料身份正确。只读数据库复核开通 succeeded、邀请 accepted、显式主管理员为该账号且成员 tenant_admin / active。未做真实客户环境或外部 SMTP 验收。
- 本任务内开发与本地验收通过，看板改为已完成。已合入 main 并推送 GitHub（`c96f99f`）。

> 本文件是**唯一**的开发状态记录：每完成一个垂直功能模块，在这里更新状态、验证证据、未完成项和下一步。[`technical-plan.md`](./technical-plan.md) 只放路线图、依赖和验收标准，不重复记录进度。不要仅依据原型页面判断功能已完成。
>
> 状态核对日期：2026-11-16（第 2 节的总体判断与覆盖表；第 3 节是按任务的验证记录，各条带自己的日期）

## 1. 继续开发前先读什么

1. [`BeeWork-prototype.html`](./BeeWork-prototype.html)：功能范围、页面、导航与交互的主依据。
2. [`BeeWork-PRD.md`](./BeeWork-PRD.md)：业务规则、字段、状态、权限和验收；PRD 漏写不代表原型功能不做。
3. [`technical-plan.md`](./technical-plan.md)：架构（含第三方引擎接入方式）、MVP 切线、阶段依赖、阻塞决策。
4. [`../README.md`](../README.md)：本地启动、账号、接口、测试命令。
5. 本文件：当前实现状态与交接注意事项。

## 2. 当前总体判断

项目的**核心产品闭环已经可以运行**：智能体（创建、编辑、测试、审批发布、版本）、知识库（Dify）、能力（Skill、MCP、API 插件、Dify 流程）、编排 OC（PII、术语、记忆、组件、意图路由）、渠道（网站、H5、开放 API）、实时会话、AI 员工门户，以及平台运营后台（租户生命周期、套餐、模型目录与 LiteLLM 同步）都有真实的服务端实现和测试。不少任务是“已完成（有条件）”：功能做完了，但缺真实供应商密钥、真实环境或生产级演练，条件写在各任务文件里。**仍没有可信的完成百分比**；进度以[任务看板](./tasks/README.md)为准。

主要缺口：评测与发布门禁（T-083）、转人工与坐席（T-081）、SSO / LDAP / 企业微信登录（暂缓）、WhatsApp / 微信 / 企业微信渠道（暂缓）、BYOK（T-012）、跨环境发布（T-013 阻塞）、Helm 与私有化部署的集群 / 正式域名验收（T-185，待环境；T-124 代码与本地验证已完成）、安全加固（T-126）、备份的生产级演练（T-174）、配额告警（T-172）、运维工单（T-101）。刚拆出的待办：渠道可配置显示引用来源（T-179）、知识库检索设置与召回测试（T-180）。

| 阶段 | 范围 | 状态 | 说明 |
|---|---|---|---|
| 0 | 工程底座 | 已完成 | Compose、迁移、按领域拆分的前后端代码、ruff / oxlint、SQLite + PostgreSQL 测试、CI、Worker 与队列、API 公共约定、中英双语框架。 |
| 1 | 租户、组织、角色权限与审计 | 已完成（有条件） | 邀请邮件、登录失败锁定与会话超时、MFA、重置密码、通知。外部存证与保留期（T-130）、SSO（T-091）暂缓。 |
| 2 | 平台定义、套餐权益与模型配置 | 大部分完成 | 模型目录、环境配置、LiteLLM 同步与连通测试、套餐版本与权益拦截、订阅快照与用量。缺：BYOK（T-012）、跨环境发布（T-013 阻塞）、多供应商真实调用验收、配额告警（T-172）。 |
| 3 | 智能体构建、审批、版本与运行闭环 | 已完成（有条件） | 创建、详情与配置检查、测试台与用例、审批驱动的发布、不可变版本与回滚、多智能体协作、LangGraph 运行时经 LiteLLM 运行。真实供应商调用依赖供应商密钥。 |
| 4 | 知识库（Dify） | 已完成（有条件） | 知识库、文档、FAQ、挂载与运行时检索、引用；Dify 已用真实环境验证，RAGFlow 未对接真实实例。FAQ 按片段存放（T-178）因 Dify 云片段接口需付费，按降级方案完成（批量导入分块 / 并发 / 限流）。待做：检索设置与召回测试（T-180）。 |
| 5 | OC、能力目录与智能体运行 | 已完成（有条件） | PII 与安全基线、术语与改写、记忆、组件编排、统一能力注册与 L2 / L3 意图路由、受控工具执行器与超时重试熔断；解释型与步骤型 Skill（T-164 已完成）、MCP、API 插件、流程连接。T-168（路由评测）部分待验收。 |
| 6 | 渠道、Widget 与端到端发布 | 大部分完成 | 网站、H5、开放 API、四级体验继承、组件库。WhatsApp、微信、企业微信、Office 插件暂缓。 |
| 7 | 运营、审批中心、评测与可观测 | 部分 | 已有：审批中心、实时会话与反馈、质量分、会话标注（T-082 待验收）、平台可观测。调用追踪（T-084）待验收；评测门禁、转人工、真实指标待开发。 |
| 8 | 完整租户设置与平台运营后台 | 部分 | 已有：成员、角色、组织、审计、模型与环境、规则与术语、通知、API 与 Webhook、登录安全、租户生命周期与双人复核、平台审计，以及创建租户、编辑与详情（T-100 验收通过）。缺：企业资料（暂缓）、运维工单（T-101）、平台角色分权（T-106 阻塞）。 |
| 9 | 生产交付 | 部分 | 已有：KMS 信封加密、对象存储与病毒扫描、备份与恢复（本机演练，生产级待 T-174）、平台可观测。缺：Helm 与私有化开关的集群验收（T-185，待环境）、安全加固（T-126）、性能验证（T-125 暂缓）。 |
| — | AI 员工门户 | 已完成（有条件） | 管理员端应用管理与门户设置、成员与席位、使用分析；员工端对话、项目、应用库、个人中心、附件（T-148 已完成）。门户登录方式（T-146 暂缓）、语音输入延期。 |

### PRD / 原型功能覆盖

状态含义：**已实现**＝服务端持久化、授权和关键行为有验证；**部分实现**＝有可运行切片但有缺口；**未开始**＝即使原型页面或菜单存在也算未开始。

| PRD / 原型模块 | 状态 | 主要缺口 |
|---|---|---|
| 全局框架、身份、租户上下文（2、6） | 部分实现 | 全局搜索（T-007 暂缓）、应用外壳补全（T-009）、平台角色分权（T-106 阻塞）。中英双语、通知中心、个人资料已有。 |
| 工作台（3.1） | 部分实现 | T-085 真实指标与智能体表现报告已实现，仍在验证，详见任务记录。 |
| 智能体（3.2 / 3.3） | 已实现（有条件） | 评测与发布门禁（T-083）、转人工（T-081）；真实供应商调用依赖密钥。 |
| 知识（3.4） | 已实现（有条件） | 检索设置与召回测试（T-180）；FAQ 按片段存放（T-178）因云订阅限制降级为批量导入优化；RAGFlow 未对接真实实例。 |
| 能力（3.5） | 已实现（有条件） | 步骤型 Skill 执行器与聊天内写确认恢复已实现并验收通过（T-164）：只做 DAG，不做条件分支与循环；使用 PostgreSQL checkpointer 保存图 continuation。 |
| 编排 OC（3.6） | 已实现（有条件） | 路由评测（T-168 部分待验收）。 |
| 渠道（3.7） | 部分实现 | 网站、H5、开放 API 已有；WhatsApp、微信、企业微信暂缓；渠道级显示引用来源（T-179）。 |
| 运营（3.8） | 部分实现 | 实时会话、反馈、质量分已有；会话标注已实现并待验收；调用追踪待验收；评测、转人工、指标待开发。 |
| 审批中心（3.9） | 已实现 | |
| 设置（3.10） | 部分实现 | 缺：企业资料与组织补全（T-090 暂缓）、SSO（暂缓）、BYOK（T-012）、数据导出审批（T-086 暂缓）。 |
| 案例数据（3.11） | 未开始 | T-110。 |
| 平台总览与租户（3.12） | 部分实现 | T-100 创建租户、编辑与详情已验收通过。缺：真实指标与区域健康（T-103 暂缓）、代管登录（T-104 暂缓）、永久删除的数据清除（T-105 暂缓）。 |
| 运维工单与操作审计（3.13） | 部分实现 | 审计已有；工单未开始（T-101）。 |
| 套餐与模型目录（3.14） | 部分实现 | 模型目录、套餐与权益已有；加购与月度账单（T-102）、BYOK（T-012）。 |
| 渠道类型、Widget 模板（3.15） | 已实现 | |
| 行业术语、PII、安全基线（3.16） | 已实现（有条件） | |
| AI 员工门户（演进 PRD） | 已实现（有条件） | 登录方式（T-146 暂缓）、语音输入延期。 |
| 数据字典 / 状态机 / 权限矩阵（4–6） | 部分实现 | 租户状态机、审批状态已实现；其余随业务模块。 |
| 非功能需求（7） | 部分实现 | KMS、对象存储、备份（本机演练）、可观测已有；性能与容量（T-125 暂缓）、安全加固（T-126）、Helm 部署的集群验收（T-185，待环境）。 |

## 3. 已实现能力与验证证据

### 工程底座

- T-009 应用外壳待验收：用户侧栏偏好改为服务端按用户保存，租户与平台后台增加可配置帮助入口及用户菜单；无权访问页面按权限提供工作台或其他可访问页面入口。浏览器验收、迁移和隔离 PostgreSQL 全量测试（1843 项，3 项跳过）通过；review 修复并复测了移动帮助、语言保存、权限回退、偏好竞态及报告页选中态。详见 [任务记录](./tasks/T-009-shell-completion.md)。
- 代码结构：后端路由按领域拆分在 `backend/src/beework/api/`（auth、audit、members、roles、organizations、platform_tenants、platform_models、tenant_models、integrations）；前端按页面拆分在 `frontend/src/pages/`，共享类型/常量/API 在 `types.ts`、`constants.ts`、`api.ts`。
- 新领域代码组织：`models/` 与 `schemas/` 已改为包（原文件内容在 `__init__.py`，导入路径不变），新领域放 `models/<domain>.py`、`schemas/<domain>.py`，减少并行开发冲突。
- 静态检查：后端 `ruff`（`backend/ruff.toml`），前端 `tsc -b` + `oxlint`，均为 0 告警。
- 测试：`docker compose exec api python -m unittest discover -s /app/tests`（SQLite）；`./scripts/test-postgres.sh` 在一次性库 `beework_test` 上做迁移 upgrade → check → downgrade base → upgrade，再跑全量（含 PostgreSQL 专用测试）。
- CI：`.github/workflows/ci.yml`（后端 lint + 迁移升降级 + 全量测试含 PostgreSQL；前端类型检查、lint、构建）。尚未在 GitHub 上实际运行过。

### 身份、组织、角色与审计（阶段 1）

- 登录/会话/CSRF、平台与企业账号分离、组织树、成员邀请与生命周期、席位、五类内置角色与自定义角色、审计查询/导出/哈希链/365 天保留，详见 README 接口列表。
- 权限：新增 `models` 模块（模型与环境 / BYOK）。**审计员不再能读取模型配置**（PRD 6.1）；迁移 0011 把已有自定义角色的 `settings` 权限复制到 `models`，保持原有行为。
- 并发：租户行锁改为 `FOR NO KEY UPDATE`。原 `FOR UPDATE` 会与写审计记录时外键所需的 `KEY SHARE` 锁互相等待，在登录与邀请并发时可能死锁；`test_tenant_row_lock_does_not_block_tenant_audit_writes` 可稳定复现修复前的问题。

### 租户生命周期与双人复核（PRD 3.12.6、PLT-052、PER-004）

- 7 种状态与 PRD 状态机一致；停用、进入待删除、永久删除必须填写原因，生成待复核操作，另一名平台管理员通过后才执行；发起人不能复核自己；72 小时未处理自动驳回。
- 访问控制：试用/正式/宽限＝正常；只读＝所有成员仅能查看与导出；停用＝仅企业管理员可登录、查看与导出；待删除/已删除＝不可登录，并撤销会话。
- 平台对租户的操作同时写入平台审计和该租户审计（标注 `operator=platform`）。
- **未完成**：试用到期/宽限 7 天/待删除 30 天的自动流转（需 Worker）；永久删除只改状态，**不清除数据、不出具删除证明**；代管登录。

### 模型目录、环境配置与 AI 网关（阶段 2）

- 环境统一为开发/预发/生产（`development/staging/production`）；迁移 0011 把旧值 `testing` 改为 `staging`。非企业版只有生产环境（RUL-004），接口返回 `available_environments`。
- LiteLLM 1.106.0 作为 Compose 服务运行（`docker.litellm.ai/berriai/litellm`，按 digest 固定；自身数据在 PostgreSQL 的 `litellm` 库）。
- 平台模型保存后同步为 LiteLLM deployment（别名 `bw-{模型ID}`，停用则删除）；同步结果记录在 `gateway_sync_status / gateway_error`，可重试。
- 租户环境保存后在 LiteLLM 中建立/更新 team（只放行该环境启用的模型；无模型时放入不可匹配的别名，避免 LiteLLM 把空列表当作“全部模型”）并签发虚拟 Key（加密存于 BeeWork）。
- 连通性测试：“链路检查”用网关凭证请求 `/v1/models`，验证 BeeWork → 网关 → 租户 Key → 模型权限，不调用供应商；“真实调用”需要有效的供应商 Key。
- 平台总览显示 LiteLLM / Dify（及可选的 RAGFlow）/ Langfuse 的连接状态。
- **未完成**：真实供应商调用验收（缺 Key）；LiteLLM 花费数据汇总为点数；BYOK；跨环境发布与审批；套餐权益与配额。

### 知识引擎（Dify）与 Langfuse

- `backend/src/beework/integrations/`：`knowledge_engine.py`（统一接口）、`dify.py`（默认）、`ragflow.py`（可选）——数据集、文档上传、解析状态、删除、检索；`langfuse.py`：连通性检查。
- **知识引擎决定（2026-11-09）：依赖知识引擎的任务一律使用 Dify**（Dify Cloud 已在真实环境验证上传、索引、检索与删除）。`KNOWLEDGE_ENGINE` 默认 `dify`；RAGFlow 客户端与假服务保留为可选实现，**不再验证**，已有的 RAGFlow 知识库仍按其引擎访问。
- Langfuse：**已对接 Langfuse Cloud**（`cloud.langfuse.com`，密钥在本地 `.env`，不入库）。平台集成状态显示已连接；用 OpenTelemetry 接口写入测试 span，16 秒后可通过 `GET /api/public/v2/observations` 读到。
- **Langfuse Cloud 旧接口将于 2026-11-16 下线**：`POST /api/public/ingestion` 只剩 score 事件，`GET /api/public/traces/*` 已返回 410。规范已要求只用 SDK ≥3（OpenTelemetry）写入、v2 接口读取，LiteLLM 侧用 `langfuse_otel` 回调。

### 本轮验证记录（2026-10-22）

- SQLite 套件：33 项通过（4 项 PostgreSQL 专用测试跳过）。
- `./scripts/test-postgres.sh`：迁移 0001→0012 升级、`alembic check` 无差异、降级到 base 再升级通过；全量测试连续多次通过（含并发审计链、触发器、并发邀请席位、锁顺序测试）。
- 开发库已升级到 `0012_gateway_sync`，`alembic check` 无差异；开发引导已创建 `reviewer@beework.dev`。
- 前端 `tsc -b`、`oxlint`（0 告警）、`vite build` 通过。
- **LiteLLM 真实实例验证通过**（本地镜像 1.106.0）：`scripts/check_gateway_e2e.py` 全部通过——平台模型同步为 deployment、平台凭证可见该模型、租户环境同步为 team + 虚拟 Key、租户 Key 只能访问已启用模型、模型停用后租户 Key 失去访问。
- 验证中发现并修复：① 该版本 LiteLLM 代理不接受客户端传入的 `mock_response`（会真实请求供应商），“链路检查”改为 `/v1/models` 权限校验；② 模型停用后租户 team 仍保留其别名，现已在模型变更时重新同步所有使用它的租户环境。
- 尚未用真实供应商 Key 做过“真实调用”。

### API 公共约定（T-001，已完成）

- `api/conventions.py`：`ApiError` 统一错误格式、`Pagination`/`Page[T]`/`paginate`、`VersionedMixin` + `check_row_version`（409）、通用列 mixin、`require_platform_admin`、名称校验、`validate_public_https_url`（SSRF）、`ensure_resource_in_scope`/`scope_filter`。平台接口已全部改用它；旧 `HTTPException` 兼容（补 `code: "error"`）。
- 验证：ruff、`test-postgres.sh`（42 项）、前端检查、网关 e2e 均通过。已知限制：422 校验错误仍无 `code`。

### Worker、任务队列与运行事件（T-002，已完成）

- PostgreSQL 任务表 + `python -m beework.worker`（Compose `worker` 服务，已取代 `audit-retention`）：`FOR UPDATE SKIP LOCKED` 取任务、指数退避、`dead`、幂等键、锁超时回收、每日审计清理定时任务；平台后台“任务”页可查看与重试。
- 运行事件：持久化到 `run_events` 并经 Valkey 唤醒订阅者，SSE 接口按租户隔离，先订阅后读历史，无空洞。
- 验证：ruff、迁移升降级 + `alembic check`、62 项测试（含 PostgreSQL 并发与真实 Valkey）、前端检查、Worker 进程端到端均通过。
- 已知限制：事件接口待 T-025 改为按 `runs` 表校验；锁超时 15 分钟；浏览器需 `fetch` 流式读取（不能用 `EventSource`）。

### 前端中英双语框架（T-003，已验收）

- `i18next` + `react-i18next`（`i18next@26.5.11`、`react-i18next@17.1.9`，已锁定）；字典 `frontend/src/i18n/{zh-CN,en}/*.json`（`common`、`nav`、`auth`、`members`、`platform`、`settings`、`audit`、`enums`），`i18n/format.ts` 提供相对时间、租户时区时间、`18.2k`/`2.48M`、百分比格式化；`npm run i18n:check` 已接入 CI。
- 语言来源：`users.locale`（迁移 0014，`PATCH /auth/me/preferences`，写审计 `auth.preferences_updated`）→ `localStorage` → `zh-CN`；顶栏、平台后台顶栏、登录页、邀请页、无权限页均有 EN / 中 切换。
- 已迁移：应用外壳、平台后台外壳、登录/邀请/无租户页、无权访问占位页，全部枚举（`constants.ts` 已删除，改用 `enumLabel`/`enumOptions`）。
- 已知限制：`members`、`settings`、`audit` 命名空间已建但为空，这些页面及 Dashboard、`CreateModal` 正文仍是中文，需分批迁移；后端错误信息暂不翻译。

### 套餐、订阅快照与配额服务（T-010a，已验收）

- 表 `plans` / `plan_versions` / `tenant_subscriptions`（迁移 0015，三套餐 v1 种子，现有租户按 `tenants.plan` + `tenants.seat_limit` 回填快照；`tenants.plan`/`seat_limit` 列保留为兼容列）。
- `beework/entitlements.py`：`get_subscription`（缺快照时懒创建）、`has_entitlement`/`ensure_entitlement`/`require_entitlement`（403 `plan.feature_locked`）、`check_quota`/`enforce_quota`（409 `plan.quota_exceeded`）、用量计数器注册表；席位逻辑（邀请、重发、接受、恢复成员）已改为读订阅快照；平台创建租户同时写订阅；`GET /api/v1/tenant/subscription`（需 `settings:view`）。
- 已知限制：只有 `seats` 注册了用量计数器，**T-020 必须注册 `assistants` 计数器**（未注册的配额调用 `check_quota` 会抛 `ValueError`，不会静默当作 0）；`environments_for_plan` 与模型可用性仍读 `tenants.plan`；平台套餐页、发布新版本、应用订阅变更、订阅与用量页、RUL-013 属 T-010 剩余部分，未做。

### 助理领域模型、列表与创建向导（T-020，已验收）

- 表 `assistants`、`assistant_visible_organizations`，`tenant_roles.scope_assistant_ids`（迁移 0016）；`draft_config` 由 `AssistantDraftConfig`（`dsl_version: 1`）定义，T-025 编译器按它读取。
- 接口：`GET/POST /assistants`、`GET/PUT /assistants/{id}`（`row_version`）、`POST …/copy|disable|enable`、`DELETE …`、`GET /assistants/summary`、`GET /assistants/model-options`。创建/复制调用 `enforce_quota("assistants")`，并在 `api/assistants.py` 注册了 `assistants` 用量计数器；名称租户内不区分大小写唯一（软删除后释放）；所有写操作写审计（分类“助手”）。
- 可见范围：组织范围角色可见本组织子树 + `all` + 指定了其组织的助理，但只能修改本组织子树内的助理；助理范围角色（SET-022）只看/改指定助理、不能新建，且只能配置工作台与助理权限，删除助理时自动从角色范围移除。
- 前端：助理列表页（统计条含配额进度、搜索/状态/组织/排序、卡片与列表视图、更多菜单、自定义确认弹窗）、4 步创建/编辑向导（保存草稿、未保存确认、配额硬限制提示），角色编辑器增加“指定助理”范围；`assistants` 命名空间中英文齐全；侧栏“助理”不再显示写死的数字。
- 已知限制：模板、驱动方式、能力挂载、AI 生成建议均为“即将开放”（后端对非空挂载/驱动返回 422）；模型选项固定取 `production` 环境（T-006 做环境切换后再改）；卡片/列表上的调用量、成功率、渠道数、月会话量待 T-026/T-040；“对话历史/编排/版本/测试/API 对接”菜单项待对应任务；删除阻断（渠道绑定）只有 `DELETE_BLOCKERS` 注册点，T-040 接入。

### LangGraph 运行时 v1（T-025，已验收，mock 模型 + 检索桩）

- 表 `runs`（迁移 0017）；`runtime/` 包：`dsl.py`（`AssistantDSLv1`）、`compiler.py`（固定管线图、节点注册表）、`llm.py`（`ChatOpenAI` → LiteLLM + 租户环境虚拟 Key）、`retrieval.py`（`Retriever` 协议 + `StubRetriever`）、`executor.py`、`tracing.py`（Langfuse SDK v3）、`jobs.py`（Worker 处理器 `runtime.execute`）。
- 接口：`POST /assistants/{id}/runs`（调试，读取草稿并冻结快照）→ 202 + `run_id`；`GET /runs/{id}`；`POST /runs/{id}/cancel`；`GET /runs/{id}/events`（SSE，改为按 `runs` 校验）。准入：租户状态、助理状态、环境网关同步、模型仍启用；点数配额待 T-011（暂跳过）。
- 取消、超时、模型/网关错误都有终止事件与可见状态；错误信息只给固定中文文案，不回显网关原文。
- **验证用的是 `mock_response` 模型，不是真实供应商**（无供应商 Key）：`scripts/check_runtime_e2e.py` 把一个临时目录模型在 LiteLLM 里替换成带 `mock_response` 的部署，真实走完 API → Worker → LangGraph → LiteLLM → SSE，并在 Langfuse Cloud 读到了 `assistant.run` + `ChatOpenAI` 两个 observation（metadata 含 tenant / assistant / run）。
- 知识检索：T-025 时只有桩实现；已由 T-033 接入真实知识引擎（见下）。
- 已知限制：见任务文件“遗留问题”。

### 会话与消息、保留期与脱敏（T-026，已验收）

- 表 `end_users`、`conversations`、`messages`、`tenant_compliance_policies`（迁移 0018）；`beework/conversations.py`（会话/消息服务、历史窗口、30 分钟无消息结束、按保留期清理）、`compliance.py`、`pii.py`（手机号/邮箱/身份证号/银行卡号基础脱敏）。
- 调试运行 `POST /assistants/{id}/runs` 现在可带 `conversation_id` 续聊（只有创建者、同一助理可续；上一条未结束返回 409 `conversation.busy`），历史窗口默认 20 条（DSL `limits.history_messages`），助理回复入库并累计 turns/tokens。
- 合规设置：`GET/PUT /tenant/compliance`（保留期 30/90/180/365 且不超过套餐 `log_retention_days`、日志脱敏、允许导出；`row_version` 乐观锁；审计 `compliance.updated`），前端“设置 → 数据与隐私”页。
- 脱敏范围：消息入库前脱敏；运行结束后 `runs.input/output` 与 `done` 事件中的文本脱敏并删除 `token` 事件（实时订阅者已收到原文，重放只看到脱敏后的 `done`，事件 `seq` 因此可能不连续）；Langfuse 通过 `mask` 函数在上传前脱敏。
- Worker 定时任务：`conversations.end_inactive`（每 5 分钟窗口）与 `conversations.retention`（每日，每租户写一条汇总审计）；会话结束触发 `CONVERSATION_ENDED_HOOKS`（T-056a 注册记忆抽取）。
- 前端：助理卡片菜单“对话历史”→ `/assistants/:id/conversations`（只读列表 + 抽屉详情）。助理详情页（T-021）建成后应把它收进“会话记录”页签。
- 已知限制：见任务文件“遗留问题”。

### 运行管线骨架（T-054a，已验收）

- 运行图改为 PRD 5.5 的固定十阶段管线 `ingress → admission → pii_input → memory → glossary_rewrite → route → execute → components → pii_output → egress`（`runtime/compiler.py`）。阶段由 `STAGE_FACTORIES` 注册，未注册的阶段直通；后续任务只用 `@register_stage("…")` 填自己的阶段。已实现：`ingress`（输入长度/空检查）、`route`（暂固定到助理自身）、`execute`（知识检索 → 模型）、`egress`；其余直通。
- 每个阶段：`step` 事件（started/completed/failed + 耗时）、Langfuse span `oc.<阶段>`（固定名称，供 T-084 瀑布图）、耗时计入 `runs.stage_ms`；`runs.pipeline_ms` = 各阶段耗时 − 模型/检索调用耗时（NFR-001 指标）；某阶段抛错时 run 失败，`runs.error_stage` 与 `error` 事件的 `stage` 带阶段名。
- `draft_config.oc`：`runtime/oc.py` 的 `OCConfig`（`oc_schema_version: 1`，六个阶段各一个子对象，默认值齐全、未知键 422），随助理 API 校验，并冻结进每次 run 的 DSL。记忆部分已按 PRD 3.6.4 定义字段（短期窗口轮数/Token/类型白名单，长期 4 个文件的 Top-K/保留期/开关）供 T-056a 使用。
- `memory` 阶段是挂点：它写入 `state["memory"]`，`execute` 会把它们放进系统提示词的“记忆”段。
- 验证：真实栈 e2e 在 Langfuse 读到 12 个 observation（`assistant.run`、10 个 `oc.*`、`ChatOpenAI`），管线自身耗时约 4–40 ms（mock 模型；模型本身约 400 ms+）。
- 已知限制：见任务文件“遗留问题”。

### OC 配置框架（T-054，已验收（有条件）；运行管线骨架见 T-054a）

- 页面：`/assistants/:id/oc[/:stage]`——页头、返回、保存草稿、提交审批、助理选择器（切换/离开前对未保存修改确认）、编排总览 + 4 组 6 个阶段导航（URL 直达，默认 PII 规则）、权限只读；助理详情“编排”页签显示六步条并跳转对应阶段。各阶段编辑页由 T-055–T-059 通过 `STAGE_PANELS` / `register_summary` 接入，当前显示“即将开放”。
- 接口：`GET|PUT /assistants/{id}/oc`、`POST /assistants/{id}/oc/submit`、`GET /oc/assistants`。保存只写 `draft_config.oc`；提交走审批事件 `rule`（助理规则变更），生效的新版本是“当前线上快照 + 只替换 OC”，不带上提示词/模型等未审批草稿，也不覆盖审批期间的其他发布；版本类型 `oc_change`。
- 验证：ruff、迁移升降级 + `alembic check`、全量 524 项、前端检查通过。**未做浏览器目视验收；六个阶段的编辑页尚未实现，页面上暂时无法改动 OC。**

### 长期记忆 v1（T-056a，已验收，检索方式待确认）

- 表 `end_user_memories`（迁移 0020；`end_users` 增加 `(id, tenant_id)` 唯一约束以建复合外键）：UserProfile（`assistant_id` 为空，同租户各助理共享）、UserMemory 与 Session 摘要（助理私有）；内容一律先经 PII 规则脱敏再写入。
- 写入：会话结束（T-026 的 30 分钟判定）触发钩子，入队幂等的 `memory.extract`（键含会话与结束时间）；Worker 经 LiteLLM 用该会话所用模型抽取，按 OC 设置（类型白名单、UserProfile 写入开关、各文件开关与保留期）写入；重复抽取会替换自己上次的输出，不产生重复。抽取失败（网关不可用、输出不是 JSON）抛错，由队列退避重试。
- 读取：`memory` 阶段（`runtime/memory_stage.py`）按 优先级 UserProfile → UserMemory → Session，各取 Top-K（OC 中的值）注入系统提示词“记忆”段；`MemoryRetriever` 接口 + `KeywordMemoryRetriever`（关键词/中文双字相关度 × 30 天半衰期的时间衰减）。按租户 + 终端用户隔离，UserMemory/Session 不跨助理，已过期条目不返回。
- 服务函数 `delete_end_user_memories`（供 T-080/T-086 调用，写审计 `memory.user_deleted`）与每日 `memory.retention` 清理。
- 顺带修复一个线程安全问题：图节点跑在 LangGraph 线程池里，原先取消检查会和主线程共用同一个 Session；现在节点内一律用自己的短会话。
- 已知限制：见任务文件“遗留问题”。

### 记忆抽取 JSON 修复（T-112，M-01 第四次复验通过）

- 抽取和纠错请求单独使用 JSON mode、低温与输出预算，按结束原因和结构校验决定是否纠错。通过校验后才进入既有写入流程。失败日志只记录元数据与失败类别。
- 本地验证通过：`test_memory.py` 40 项、`test_worker.py` 18 项、`test_runtime.py` 28 项、`test_portal_profile.py` 14 项、Ruff 0.14.0。HTTP 模拟传输验证了抽取与比对请求参数的隔离。
- 未验（沙箱限制）：Docker、PostgreSQL、真实 LiteLLM 主备模型与 Worker 冒烟。详见 [T-112 完成记录](./tasks/T-112-memory-extract-json.md#完成记录)。
- 2026-12-07 返修轮（任务 124）：抽取响应整体解析为单个顶层 JSON 对象。F-01 探针确认格式错误触发一次纠错，合法嵌套条目正常写入。记忆、Worker 和运行时共 87 项回归通过。PostgreSQL 迁移升降级通过，全量套件分两段共 2,355 项通过。隔离 Compose、前端检查、LiteLLM 网关和 Worker 记忆读回冒烟通过。运行时 E2E 脚本的基线断言及真实供应商主备模型验证仍待处理。详见 [第 2 轮完成记录](./tasks/T-112-memory-extract-json.md#第-2-轮完成记录)。
- 2026-12-08 返修轮（任务 142b）：128 复验关闭 F-01。M-01 恢复 Markdown 围栏和带说明文字的唯一 JSON 对象解析，保留对畸形外层及多对象的拒绝。记忆、Worker 和运行时共 89 项回归通过。详见 [第 3 轮完成记录](./tasks/T-112-memory-extract-json.md#第-3-轮完成记录)。
- 2026-12-10 返修轮：修复 147c 残留中-01。说明中的 `[A/B]` 与 `{示例}` 均可随唯一 JSON 对象一次解析并写入。隔离 Valkey 环境中 89 项指定回归全部通过，待复验。详见 [第 5 轮完成记录](./tasks/T-112-memory-extract-json.md#第-5-轮完成记录)。
- 2026-12-10 第二次返修：修复 147d 发现的开头方括号标签误判，支持嵌套标签。三条历史反例均一次请求写入，89 项指定回归全部通过，待复验。详见 [第 6 轮完成记录](./tasks/T-112-memory-extract-json.md#第-6-轮完成记录)。
- 2026-12-10 第四次复验重跑：Copilot CLI（mai-code-2-flash）复验 `bfb1d83` 通过，高危 0，中-01 关闭。三条历史反例均在一次请求后写入摘要 `ok`，数组、多对象和畸形外层仍触发纠错。隔离 Valkey 下 89 项指定回归通过。真实模型和全量集成验证的状态见 [第 7 轮复验记录](./tasks/T-112-memory-extract-json.md#第-7-轮)。
- 2026-12-11 合并验证：M-01 合入包改名后的 `main`，解析器位于 `backend/src/zhideck/memory.py`。隔离 Compose 下指定回归 89/89、PostgreSQL 迁移检查及后端全量 2,381/2,381 通过。Ruff、前端类型检查、Lint、构建和本地 LiteLLM 网关冒烟通过。真实主备模型 JSON mode 待验证。详见 [第 8 轮合并验证](./tasks/T-112-memory-extract-json.md#第-8-轮)。

### 助理发布与不可变版本（T-024a，已验收）

- 表 `assistant_versions`（迁移 0021）：`snapshot` 含完整草稿配置、基础信息和冻结的运行时 DSL；ORM 层禁止 UPDATE，PostgreSQL 触发器 `trg_assistant_versions_immutable` 拒绝 UPDATE（DELETE 保留，便于租户/助理清除时级联）。版本号 vX.Y（首次 1.0，之后 1.1、1.2…）。
- 接口：`GET /assistants/{id}/publish-preview`、`POST /assistants/{id}/publish`、`GET …/versions`、`GET …/versions/{vid}`、`GET …/versions/compare?from=&to=`（版本 ID 或 `draft`；提示词给行级 diff）、`POST …/versions/{vid}/restore`（覆盖草稿，带 `row_version`，不上线）、`POST …/versions/{vid}/rollback`（用历史快照生成新版本并上线，草稿不变）。发布/回滚写审计 `assistant.published` / `assistant.rolled_back`。
- 运行时：`POST /assistants/{id}/runs` 新增 `target: "live"`，执行线上版本的冻结快照（`source=test`，`runs.version_id` 记录版本）；草稿运行不受影响，发布后继续编辑草稿也不会改变线上行为。
- 发布前检查（最小版）：名称/简介、模型仍启用、环境网关已同步；草稿与线上无差异时拒绝。完整“配置检查”属 T-021。
- 前端：助理卡片菜单新增“发布”（预览变更与阻断项、填写发布说明）与“版本管理”（时间线、查看快照、恢复、回滚、对比任意两个版本/草稿）。
- 已知限制：见任务文件“遗留问题”。

### 助理详情与配置检查（T-021，已验收）

- 详情页 `/assistants/:id`：页头（状态、版本、发布更新、更多菜单）、8 个页签；“概览”（配置检查、配置路径、基础配置、完整提示词弹窗）与“能力”（挂载分组列表，失效红色）为真实数据；“版本”“会话记录”链接到已有页面；其余页签“即将开放”。
- 接口 `GET /assistants/{id}/checks`、`GET /assistants/{id}/mounts`；发布预览新增 `warnings`。配置检查规则见任务文件完成记录。
- 挂载解析走 `capabilities.MOUNT_RESOLVERS` 注册表，目前无已注册类型，挂载写入仍不可用。
- 验证：ruff、`test-postgres.sh`（177 项）、前端 tsc/lint/i18n:check/build 通过；未目视检查页面。

### 审批引擎与审批中心（T-022，已验收）

- 表 `approval_policies`（每租户 7 个事件，懒创建默认值）、`approval_requests`（含部分唯一索引：同对象同类型仅一个待审批单）、`approval_comments`；`tenant_roles.approver_tags`（安全负责人 / 知识负责人标记）。迁移 `0022_approvals`。
- 引擎 `beework/approvals.py`：`submit_change`、`decide`、`withdraw`、`retry_apply`、动作注册表、`approvals.apply` 与 `approvals.sweep`（7 天过期、24 小时催办）作业、通知钩子。
- 审批权限独立于模块权限（PER-001）：审批人无需 `approvals:view` 即可审批；可见范围按申请人 / 审批人 / 管理员 / 审计员限定。
- 接口与界面：审批策略（设置 → 审批策略）、审批中心（指标卡、筛选、审阅抽屉、通过/驳回/撤回/评论/重试）、侧栏待办角标、角色编辑器“审批负责人”。
- 未完成：真实来源操作（T-024 起）；站内通知（T-023）；Webhook（T-087）。验证：ruff、`test-postgres.sh`（203 项）、前端检查通过；未目视检查页面。

### 站内通知中心（T-023，已验收）

- 表 `in_app_notifications`（迁移 `0023_notifications`）；服务 `notifications.notify`（同事务写入、站内链接白名单）；接口 `GET /notifications`、`/notifications/unread-count`、`POST /notifications/{id}/read`、`/notifications/read-all`。
- 顶栏铃铛（未读红点、全部/未读面板、点击已读并跳转、60 秒轮询）与 `/notifications` 列表页。已接入：审批（提交/催办/通过/驳回/过期/生效失败）、成员接受邀请、租户状态变更。
- 未完成：评测、预算告警等其他事件由各自任务接入；SSE 推送；保留期清理。验证：ruff、`test-postgres.sh`（210 项）、前端检查通过；未目视检查页面。

### 助理发布接入审批（T-024，已验收）

- 发布与回滚走 `submit_change(event="publish")`：策略关闭立即生效（201），开启返回 202 并建审批单；通过后由 worker 执行动作 `assistant.publish`，上线提交时冻结的快照，成功后通知负责人与申请人。执行前重新校验，失败可在审批中心重试。
- 助理列表/详情显示“审批中”，有待审批单不可删除；预览接口返回审批要求；版本快照关联审批记录。
- 未完成：发布前自动运行测试用例（T-027）；开发租户需第二位管理员或关闭发布审批才能发布。验证：ruff、`test-postgres.sh`（220 项）、前端检查通过；未目视检查页面；`check_runtime_e2e.py` 本机因 URL 校验无法运行。

### 测试控制台与测试用例（T-027，已验收）

- 表 `assistant_test_cases`、`assistant_test_runs`（迁移 `0024_testcases`）；批量运行由 Worker 作业 `testcases.run` 执行，逐条走完整运行管线后由可替换的评测模型判定；发布/回滚提交审批时对待发布快照自动跑一遍并写入审批单检查项。
- 前端：详情页概览右侧实时测试控制台（流式、选版本、添加为用例）、“测试用例”页签（CRUD、运行单条/全部、进度、结果与判定理由）。
- 限制：**仅用假模型验证，评测判定未用真实模型跑过**；检索为桩；环境固定生产；未目视检查页面。验证：ruff、`test-postgres.sh`（248 项）、前端检查通过。

### 登录安全、顶栏环境、生命周期自动流转与网关同步入队（T-004 / T-006 / T-005，已验收）

- T-004：账号连续 5 次失败锁定 15 分钟（423 `auth.locked`）、IP 1 分钟 20 次失败 429、不泄露账号是否存在；会话有效期与空闲超时可配置（默认 12 小时 / 120 分钟），后台轮询不续期；锁定通知企业管理员。迁移 `0025`。
- T-006：`X-Environment` 与 `current_environment` 依赖（非企业版选预发/开发 403）、顶栏环境切换与健康点、侧栏租户卡显示套餐名、`/auth/me` 增加 `plan` 与 `environments`。
- T-005：每小时自动流转（试用到期→停用、宽限 7 天→只读、待删除 30 天→已删除，标注“数据尚未清除”）；平台可创建试用租户；网关同步改为 Worker 作业并立即返回 `pending`；只读/停用租户的虚拟 Key 在 LiteLLM 中被拦截、恢复后解除。迁移 `0026`。
- 验证：ruff、`test-postgres.sh`（291 项）、前端检查；**网关与运行时 e2e 已在真实栈上通过**（含停用租户 Key 被拒绝）。未目视检查页面。

### 知识库文档（T-031，已验收，有条件）

- 上传（扩展名 + 内容嗅探 + 50 MB + 存储配额，同名覆盖/保留两者）、Worker 流水线（上传到引擎 → 退避轮询 → 回写分片数/失败原因，5 分钟清扫兜底）、网页 URL（公网 https 校验、逐跳重定向、20 MB）、重新索引、软删除、下载（attachment + nosniff + CSP sandbox）、分片预览；复制/删除知识库联动文档；RAGFlow 与 Dify 共用同一引擎接口。迁移 `0031`；原文件存在 API 与 Worker 共享的卷 `knowledge_uploads`。
- 验证：ruff、`test-postgres.sh`（445 项）、前端构建与 i18n 检查、假服务端到端（RAGFlow 与 Dify 两种配置）；**Dify 真实账号**验证了 Markdown 的上传→索引→分片→删除。**RAGFlow 未验证；PDF/DOCX/HTML 与大文件耗时未验证；页面未在浏览器里看过。**

### 知识库（T-030，已验收，有条件）

- 知识库列表/创建/详情与设置/复制/删除；Worker 把每个知识库同步为 RAGFlow 的文档与 FAQ 两个数据集（FAQ 库只有 FAQ 数据集）；改向量模型或切片策略触发“新建下一代数据集 → 重新索引 → 切换 → 删旧”的重建，期间旧索引继续服务；RAGFlow 未配置时创建照常成功并提示；每小时补同步。文档数、FAQ 数、引用数通过注册点接入（T-031 / T-032 / T-033）。迁移 `0029`。
- 验证：ruff、`test-postgres.sh`（385 项）、前端构建与 i18n 检查；`check_knowledge_e2e.py` 在真实 API + Worker + **假 RAGFlow**（`scripts/fake_ragflow.py`，compose profile `fake-ragflow`）上通过。**没有真实 RAGFlow：第 0 步对接验证与真实跑通未做；页面未在浏览器里看过。**

### 套餐管理与用量汇总（T-010 / T-011，已验收）

- T-010：平台“套餐与权益”页（发布新版本、应用订阅变更到租户，已有租户保留旧快照；有租户在用的套餐不可删除）；环境可用性改读订阅权益；同一套餐重复应用沿用租户席位。
- T-011：Worker 每 5 分钟从 LiteLLM `/spend/logs/v2` 拉取逐条花费，按 Key 别名归属租户/环境、按 `spend_logs_metadata` 归属助理/来源，按目录扣点换算入 `usage_records`（请求 ID 去重，PostgreSQL advisory lock）；月度点数与会话数配额生效；预算告警每阈值每月一次，100% 可暂停开发/预发（封禁其虚拟 Key，月初或调高预算后恢复）；设置 → 订阅与用量页与 CSV 导出。迁移 `0028`。
- 验证：ruff、`test-postgres.sh`（362 项）、前端构建与 i18n 检查；`check_usage_e2e.py` 在真实栈通过。**只用 `mock_response`，无真实供应商 Key；页面未在浏览器里看过。** 遗留见两个任务文档。

### 租户 API 密钥、开放对话 API 与网站渠道（T-028 / T-040，已验收）

- T-028：设置 → API 密钥（明文只显示一次、只存哈希与掩码、吊销立即生效、成员暂停/移除时吊销其密钥）；开放 API `/v1`（`POST /v1/assistants/{id}/chat`、`GET /v1/conversations/{id}/messages`，生产跑线上版本、开发/预发跑草稿，SSE，统一错误信封，独立 OpenAPI 文档 `/v1/docs`）；按租户 QPS 的 Valkey 令牌桶（429 + Retry-After）。迁移 `0027`。
- T-040：网站渠道（草稿 → 发布快照，受“接入新的外部渠道”审批策略约束；域名白名单 + site_key + 访客令牌；`/v1/widget/*` 与 `widget.js`）；渠道页、助理详情“渠道”页签（含开放 API 接入说明）。
- 验证：ruff、`test-postgres.sh`（337 项）、前端检查；真实栈上 `check_open_api_e2e.py` 全部通过，真实 `widget.js` 经 jsdom 完成一次对话。**只用 LiteLLM `mock_response` 验证，没有真实供应商 Key；未在真实浏览器里验证挂件。**

### 知识挂载与运行时检索（T-033，已验收（有条件）：Dify 已用真实环境验证，RAGFlow 按决定不验证，真实模型未验证）

- 助理可挂载知识库（`mounts.kb`）：`GET /capabilities/candidates?kind=kb` 只列出“已索引”的知识库（按组织范围过滤），创建/编辑校验（只能新挂载已索引的本租户知识库，最多 10 个；已有的失效挂载不阻止保存）；`MOUNT_RESOLVERS["kb"]` 报告 `available` / `disabled`（无已索引内容）/ `deleted`，失效挂载进入配置检查（GLB-083）；知识库“被引用数”统计草稿与线上版本（`knowledge_mounts.py`）。向导第 3 步与详情页“挂载能力”弹窗已接入选择器。
- 运行时：`StubRetriever` 已被 `EngineRetriever` 取代（引擎的 `search` 对 RAGFlow、Dify 都已实现），FAQ 优先、阈值取知识库设置，检索进入 Langfuse span `oc.retrieval`；`retrieval.mode` 取值 `none` / `ragflow` / `dify` / `stub`。引用写入 `done` 事件、`runs.output` 与新列 `messages.citations`（迁移 0032），会话详情、开放 API 响应与测试控制台都能看到；测试控制台的“检索：桩实现”标识已移除。
- 租户安全：运行时只按 `kb_id` 解析租户当前的知识库行得到 dataset，DSL 里写的 dataset ID 不被信任；快照仍记录发布时的引擎与 dataset ID。
- 验证：ruff、迁移升降级 + `alembic check`、全量 472 项后端测试、前端检查通过；真实走 HTTP 的测试（假 RAGFlow / 假 Dify 引擎）覆盖“上传 → 索引 → 挂载 → 提问 → 带引用回答”、未索引/他租户知识库不可挂载、失效挂载、引用计数、引擎失败、删除后不再检索；隔离栈上 `scripts/check_retrieval_e2e.py` 在 RAGFlow、Dify 两种假引擎下均通过（真实 Worker + LiteLLM `mock_response` + Langfuse）。
- **真实 Dify Cloud 验证（2026-11-09）**：`check_retrieval_e2e.py`（`E2E_ENGINE=dify`）在真实 Dify 上通过——上传 Markdown、Dify 真实索引（高质量嵌入）、挂载、提问、语义检索得到带引用的上下文（直接调用 `search` 得分 0.814，阈值 0.62 通过）、删除知识库后不再检索；回答仍由 LiteLLM `mock_response` 模型产生。验证中发现并修复两个只有真实引擎才暴露的问题：Dify 对**没有任何已索引内容的 dataset** 检索会返回 `400 … 404 Not Found`（标准知识库总有一个空的 FAQ dataset），现在只检索有已索引文档 / 已发布 FAQ 的 dataset；以及 Dify 套餐有 API 速率限制（403 “request rate limit of your subscription”），触发时检索按 `runtime.knowledge_error` 失败。
- **仍未验证**：RAGFlow（没有可用的实例）、真实模型下的回答质量、阈值是否合适（默认 0.62 在这份短文档上够用，但只试了一份）、更大的文档与多知识库挂载下的延迟，以及 Dify 速率限制下的表现（每次提问 1 次检索，运行时没有重试）。

### FAQ 生命周期与推送（T-032，已验收，有条件）

- FAQ 表（`faqs`，迁移 0033）与命中记录（`faq_hits`）；状态机 草稿 → 已发布 → 已过期，可取消发布、改日期后重新发布；发布才推送到该库的 FAQ dataset，取消发布 / 过期 / 删除 / 知识库删除时从引擎移除，知识库复制与重建会带上已发布的 FAQ。Dify 上一条 FAQ 是一个单分段文档（分段 API 为付费功能）。
- 每小时任务 `knowledge.expire_faqs`：到期置为已过期（幂等）、卡住的推送标记失败、清理旧命中；运行时检索到的 FAQ 写入命中，列表显示近 30 天命中数。
- 接口 `/knowledge-bases/{id}/faqs`（列表/搜索/筛选、增改删、复制、发布/取消发布、重试、CSV 导入预览与逐行错误）；运营可编辑草稿与导入，发布与删除需要 `faq:publish` / `faq:delete`。前端知识库详情页 FAQ 页签已实现。
- 验证：ruff、迁移升降级 + `alembic check`、全量 507 项、前端检查通过；假 Dify / 假 RAGFlow 覆盖“草稿检索不到、发布后以 FAQ 引用作答”。**未做真实 Dify 端到端、未在浏览器目视验收；审批未接入；FAQ 检索阈值待调。**

### 缺陷修复：退出登录与租户编辑（2026-11-09）

- **退出登录 403**：写请求的来源校验要求 `Origin` 与 `APP_ORIGIN`（`http://localhost:5173`）完全相同，用 `http://127.0.0.1:5173` 打开页面时登录能成功（登录不校验），之后所有写操作（含退出登录、租户生命周期）都被 403 “请求来源不合法”。现在开发环境下 `localhost` / `127.0.0.1` / `[::1]` 同端口互通（`Settings.origin_allowed`），非开发环境仍要求完全一致。真实栈上两种来源登录后退出均返回 204。
- **租户编辑**：`PATCH /platform/tenants/{id}` 可改创建时的全部字段——名称、工作区标识（唯一）、套餐、席位上限（不低于已使用）、数据区域、首位企业管理员的姓名/邮箱（唯一）/重置密码（其现有会话失效）、试用中租户的到期日；已删除的租户 409；套餐/席位变更写新的订阅快照，全部审计为 `tenant.updated`（密码只记“已重置”）。租户列表的“编辑”弹窗与创建表单共用同一组字段组件（`TenantFields`）。
- **生命周期不再双人复核**：停用、进入待删除、永久删除现在直接生效（原因可选，仍审计）。由配置 `TENANT_LIFECYCLE_REVIEW`（默认 `false`）控制，设为 `true` 即恢复 PRD PLT-052 的复核流程；已有的待复核请求仍可复核。这偏离 PRD 3.12.6 / PLT-052，是按产品负责人的决定暂时关闭。
- 验证：ruff、全量 512 项通过；前端检查通过；未做浏览器目视验收。
- **知识库页显示“前端框架已就绪”占位页**（T-030 起的前端路由缺陷，不是权限或 Dify 问题）：侧栏每一项都会自动生成占位页路由，`/knowledge` 没有被排除，占位页路由排在真实页面前面抢先匹配，知识库列表/创建/详情页（含 FAQ 页签）因此一直没法从界面进入。现在用 `REAL_PAGES` 集合排除所有已有真实页面的入口；`/capabilities`、`/workflows` 仍是占位页（对应任务未做）。**浏览器里没有目视验证，请刷新页面后确认。**

### 统一前端样式（2026-11-09）

- 新增设计规范 [`design-system.md`](./design-system.md) 与统一样式层 `frontend/src/design-system.css`（在 `App.css` 之后加载）；字号、字重、圆角、控件高度等令牌在 `index.css`。
- 全部页面共用：页面标题 24px、小标题 11px、副标题 13px；卡片标题 16px；按钮/输入/下拉 13px、高 36px；表格表头 12px、单元格 13px；徽章 11px。`App.css` 里原来 260 处零散的 8–27px 字号全部换成 7 档令牌，新增 `npm run style:check` 防止再写具体 px 字号。
- 之前不一致的原因：没有显式字号的页面（助理、知识库等）落回浏览器默认（h1 约 32px、正文 16px、输入框默认字体），其余页面又写死 9–13px。已统一页头（含各页历史类名）、返回链接（`.back-link`）、搜索框、裸表格（`.data-table`）和平台侧栏分组间距。
- 验证：`tsc -b`、lint、`i18n:check`、`style:check`、build 通过；用无头 Chrome 截图逐页对比了企业端（工作台、助理列表/详情/编排页签、OC、版本、知识库列表/详情/创建、审批、审计、成员、设置各页、通知、渠道）与平台端（总览、租户、后台任务、模型、套餐、审计）。
- 注意：Docker 里的前端开发服务器对挂载目录的文件变更有时不会热更新（改了 TSX 页面仍显示旧版），遇到页面与代码不一致时先 `docker compose restart web`。

### 平台 PII 规则与安全基线（T-050，已验收（有条件））

- 平台后台新增“PII 规则”“安全基线”页：5 条默认平台 PII 规则（OC-013）与 7 条预置基线（PLT-140）随迁移 0034 写入；规则的新增、编辑、启停、删除、搜索与状态筛选、正则/保留天数校验已实现；基线里的 PII 条目是规则集引用，不重复存匹配内容。
- 强制规则的新增、停用、下线、删除走双人复核（72 小时失效，发起人不能复核，驳回必填原因；`PLATFORM_RULE_REVIEW` 可关闭）；其余变更直接生效。全部写操作写平台审计。
- 服务接口：`baseline_rules_for_tenant`（按套餐 / 区域 / 行业下发，草稿不下发）、`retention_limit_for_tenant`（租户保留期上限与默认值，已接入“数据与隐私”页）、`list_platform_pii_rules`、`resolve_ruleset`，供 T-052 / T-055 与运行时使用。
- 验证：ruff、迁移升降级 + `alembic check`、全量 547 项、前端检查通过，无头 Chrome 看过页面与弹窗。**规则尚未在运行时执行（T-055）；租户行业字段待 T-051；未做浏览器里的完整复核点击流程。**

### 统一行业字典与平台行业术语表（T-051，已验收（有条件））

- 平台统一行业字典 `industries`（6 个初始行业，可新增、改名、停用；被引用的行业不能删除），租户新增 `industry` 字段（创建 / 编辑租户时选择，默认通用办公）；T-050 的“金融行业”下发范围现在按租户行业（banking / insurance）判断。
- 平台后台“行业术语表”页：术语库列表与术语表、搜索（术语与别名）、新增 / 编辑 / 删除术语与术语库（有租户继承时二次确认）、CSV / TXT 导入（预览识别条数与错误行、重复术语跳过或覆盖）；解析器 `glossary_parser.parse_terms` 是纯函数，供 T-053 复用；预置零售电商、保险、银行金融三库。
- 验证：ruff、迁移升降级 + `alembic check`、全量 568 项、前端检查通过，无头 Chrome 看过页面。**继承数暂按同行业租户计（T-053 改）；术语尚未在运行时使用；未在浏览器里走完导入流程。**

### 继承覆盖引擎与租户规则库（T-052，已验收（有条件））

- 纯函数引擎 `governance/inheritance.py` 按 OC-012 计算平台 → 租户 → 助手三层的生效 PII 规则（覆盖、强制规则、三个开关、计数），T-053 / T-055 复用；租户层存储 `tenant_pii_rules`（自建或覆盖，`from_id` 指向被覆盖的平台规则）与继承开关 `tenant_pii_settings`（迁移 0036）。
- “设置 → 规则库”：继承链、继承平台规则开关、全部生效 / 仅租户级筛选、编辑继承规则生成覆盖、切换启用生成覆盖、恢复、删除自建；变更受“助理规则变更”审批策略约束；平台 PII 规则页与租户页共用 `components/pii/` 的表格与弹窗（三种模式）。
- 验证：ruff、迁移升降级 + `alembic check`、全量 599 项、前端检查通过，无头 Chrome 看过页面。**助手层与运行时执行在 T-055；未在浏览器里点过编辑 / 恢复 / 审批流程。**

### 租户术语表（T-053，已验收（有条件））

- 纯函数引擎 `governance/term_inheritance.py`：行业术语库（租户多选并排序，同名术语取靠前的）→ 租户（覆盖、隐藏、自建）→ 助手（含“继承租户术语表”开关）；租户层存储 `tenant_terms` 与继承选择 `tenant_glossary_settings`（迁移 0037），术语读时计算、不复制。
- “设置 → 术语表”：继承链、行业标签（切换与调整顺序）、术语表（层级、编辑生成覆盖、恢复、删除即隐藏、“本层已删除 N 条继承术语 · 全部恢复”）、导入（复用平台解析器与导入弹窗，预览与重复处理）；变更受“助理规则变更”审批策略约束；新租户开通时按行业预置继承；平台术语库的“继承租户数”改为实际继承数。
- 验证：ruff、迁移升降级 + `alembic check`、全量 636 项、前端检查通过，无头 Chrome 看过页面。**术语尚未在运行时使用（T-057）；助手层在 T-055；未在浏览器里点过完整流程。**

### OC · PII 与安全基线执行（T-055，已验收（有条件））

- 运行时 `pii_input` / `pii_output` 阶段执行平台 → 租户 → 助手三层 PII 规则与下发给租户的安全基线（提示词攻击、内容安全）：拦截时不检索、不调模型直接返回拦截提示，脱敏后的消息才进入记忆 / 检索 / 模型，输出规则存在时回复先过规则再一次性下发；命中只记规则 / 层级 / 动作 / 阶段，不记原文。检测器：正则（带 50 ms 超时）、关键词、Presidio（`classifier`，可选 compose profile `pii`）、LiteLLM 判定模型（`llm_judge`）；外部检测器不可用时放行并记“检测器失败”。
- 会话日志、运行内容与 trace 的脱敏改用该租户生效的规则（无脱敏规则时回退固定模式）；OC 页“PII 规则”阶段（助手层、继承链三级、两个开关、覆盖 / 恢复 / 自建）与编排总览 PII 摘要已可用。
- 验证：ruff、全量 677 项（含 T-053）、前端检查通过；100 条规则 PII 阶段 p95 约 0.5 ms；无头 Chrome 看过页面。**未连真实 Presidio / 判定模型；未在浏览器里点过助手层规则流程；工具返回护栏在 T-071。**

### OC · 助手术语表与问题改写（T-057，已验收（有条件））

- 运行时 `glossary_rewrite` 阶段：按 行业 → 租户 → 助手 合成生效术语，问题里出现术语或别名时把其余名称追加为检索同义词（本地、确定性，不调模型）并把定义写入系统提示词；可选的问题改写（指代消解、口语规范化、拆分、翻译、自定义提示词）经 LiteLLM 一次结构化调用完成，1.5 s 超时 / 出错 / 输出异常回退原问题，对话保留用户原文，改写与同义词记入 step 事件、span 与 `runs.output.query`。
- OC 页“术语表”“问题改写”阶段与改写测试（`POST /assistants/{id}/oc/rewrite-test`，只显示发生变化的步骤，`source=debug`）已可用；改写模型只能选本租户已启用的对话模型。
- 验证：ruff、全量后端测试、前端检查通过；无头 Chrome 看过两个阶段页。**未连真实模型（PRD 示例的真实改写结果未取得）；改写默认关闭；“仅低置信度改写”的触发在 T-058；未在浏览器里点过助手术语编辑流程。**

### 助手入口整理（体验调整，非任务编号）

- 助手页改为“左侧统一导航 + 右侧内容”，按上线顺序：概览 → 基础 → 能力 → 编排（进入后展开六个阶段）→ 渠道 → 测试 → 发布与版本；会话记录、依赖收进“更多”。OC 页复用同一个导航。旧的 `?tab=orchestration|versions|conversations` 链接自动跳到对应页面。
- “基础”页就地编辑名称、简介、分类、提示词、模型、语言、可见范围和体验设置，保存即写入草稿；原编辑向导已删除。新建只填名称、简介、组织、分类、模型，创建后直接进入助手页补其余配置。列表卡片菜单只保留发布、复制、启停、删除。
- 验证：`tsc -b`、lint、`i18n:check`、`style:check`、build 通过；无头 Chrome 看过列表、新建弹窗、概览、基础、OC 页。**未点过保存与新建的完整流程；后端无改动。**

### 2026-11-10 需求变更：智能体统一与 AI 门户

依据演进 PRD `docs/PRD-ai-portal-and-agent-evolution.md` 与原型 `docs/ai-portal-prototype.html` 调整了任务看板（详见 `tasks/README.md` 顶部说明与各规格末尾“需求变更”一节）：

- 界面只保留“智能体”= 原助理（现有 `assistants` 领域、OC、渠道、版本全部沿用），新增 T-067 改术语与导航；表名、接口、权限码不改。
- Chatflow / Workflow 归“流程画布”：T-060 返工为只做流程画布并增加发布版本（第一版在分支 `task/T-060-agent-domain`，未合入）；能力中心新增“流程连接”T-075（本平台已发布画布 / Dify）。
- 改写 T-061（智能体编辑器补全与工具调用运行时，取消“驱动方式”）、T-066（一层叶子智能体协作，取消协作组与五种模式）；T-058、T-062–T-064、T-070、T-071、T-056、T-091 补充变更说明。
- 新增 AI 门户：V0.4 的 T-140–T-145、T-147，V1.0 的 T-095、T-146、T-148。
- 演进 PRD 中“前端模拟 / localStorage”的实现方式不沿用：所有门户数据、可见性与开关都由服务端持久化和判定。
- 用户确认（2026-11-10）：智能体创建保持简化新建弹窗 + 详情页就地编辑；门户员工 `employee` 不占席位；Coze / n8n / 通用 HTTP 流程连接不在当前计划；语音转写默认 `gpt-4o-mini-transcribe`（开发负责人选定）。

### T-067 术语统一与导航改版（待验收）

- 用户可见文案统一为“智能体 / Agent”（前后端、审计分类、网页挂件）；权限模块名：`assistants`=智能体，`agents`=流程画布；左侧导航按“构建 / 发布与运营 / 管理”分组，“流程画布”入口为占位（T-060 返工后接入）。内部标识、旧深链保持不变。
- 验证：ruff；全量后端 709 项；前端 tsc / lint / i18n / style / build；无头 Chrome 看过列表与详情页。

### T-060 流程画布领域基础（返工后；**已下线，见 T-169**）

- `agents` 表现在只放 Chatflow / Workflow（界面“流程画布”）；草稿与已发布版本分开，发布生成不可变版本（`flow_versions`），保存草稿不影响线上；配置检查、复制为草稿、停用 / 启用、软删除、引用查询、环检测、节点调用目标失效标红。列表 / 创建 / 编辑器外壳已接入，导航“流程画布”为真实页面。
- 验证：ruff；全量后端（含迁移升降级）；前端 tsc / lint / i18n / style / build；无头 Chrome 走了新建 → 发布流程。**画布与各配置页是占位（T-062–T-064）；流程连接与门户应用的引用待 T-075 / T-140 注册。**

### T-071 受控工具执行器（待验收）

- `tools/`：`safe_request`（解析一次、全部地址须为公网、连接固定到已校验地址、不跟随重定向、1 MB 响应上限、30 秒超时）、`invoke_tool`（挂载与勾选、深度、Schema、写操作确认与幂等、输出护栏、凭证擦除）、`tool_invocations` 记录（只存元数据，迁移 0039）。新增开关 `ALLOW_INSECURE_TOOL_URLS`（默认关）。
- 验证：ruff；全量后端（含迁移升降级）；26 项新增测试含一个真实本地套接字测试。**尚无 provider、运行时未调用；真实 TLS 固定地址校验待 T-072 / T-075 验证。**

### T-070 能力目录、挂载选择器与引用完整性（待验收）

- 统一的挂载类型注册（解析器 + 候选 lister）、`resource_references` 引用表（智能体与流程保存时整体重算，迁移带回填）、`references_to` / `invalid_references`、挂载选择器支持全部 7 种类型（现仅知识库可挂载）、智能体“依赖”页（渠道 / 智能体 / 流程 / 门户应用，只读可筛选）、`mount_settings`（允许的工具、委派描述）后端字段。CAP-053 例外记入 architecture.md。
- 验证：ruff；全量后端（含迁移升降级）；前端 tsc / lint / i18n / style / build；无头 Chrome 看过挂载弹窗与依赖页。**其余能力类型待 T-066 / T-072–T-075 注册；阻止删除的门户 / 渠道场景待 T-140。**

### T-140 AI 门户 · 应用管理（待验收）

- 新权限模块 `portal`；`portal_apps` 表（迁移 0041）；管理员端“AI 门户 → 应用管理”：把已发布的智能体添加为门户应用，配置员工端名称、说明、分类、可见范围（全公司 / 指定组织含下级 / 仅管理员）、推荐，上架（逐项检查）/ 下架 / 删除；已上架不可换来源；`visible_apps` 是员工可见性的唯一判定函数（T-143 / T-144 复用）；被已上架应用使用的智能体不能删除，依赖页显示门户应用。
- 验证：ruff；全量后端（含迁移升降级）；前端 tsc / lint / i18n / style / build；无头 Chrome 走通添加 → 上架。**门户设置 / 登录与身份 / 使用分析页签为“即将开放”；来源仅智能体（连接待 T-075）。**

### T-066 多智能体协作（一层叶子智能体）（待验收）

- 能力页“多智能体协作”开关；叶子规则（已发布、未停用、自身不协作 / 不挂载、不能挂载自己、被挂载者不能开协作 409）、委派描述必填、失效挂载阻断发布；叶子作为工具 `agent:{id}` 进入主智能体的工具循环，运行**线上版本快照**，深度 2、不能再委派，答案经主智能体输出规则；依赖页签显示被哪些主智能体挂载。
- 已知限制：只在假模型下验证，真实多智能体对话待 Key；叶子的 token 未并入主运行；叶子的 LLM 子 span 未挂到主 trace。验证见任务文件完成记录。

### T-061 智能体编辑器补全与工具调用运行时（待验收）

- 智能体新增角色、回答风格、备选模型、温度、最大输出 token（旧数据读取补默认值）；`driven_by` 不再写入或显示（字段保留可读）。`execute` 阶段升级为工具调用循环：MCP / Skill 工具经 T-071 执行器、最大 8 轮、超时、未勾选 / 编造工具拒绝、结果经输出规则、每次调用一个 span；主模型失败时切换备选模型一次；挂载设置里可勾选允许的工具并写委派描述（编辑器能力页）。
- 已知限制：只在假模型 + 假 MCP 下验证，真实模型与真实 MCP 待 Key / 服务；知识库检索仍是自动前置步骤；API 插件 / 流程连接 / 叶子智能体工具待 T-073 / T-075 / T-066；写操作确认没有交互流程（回传失败文字不执行）。验证见任务文件完成记录。

### T-147 AI 门户 · 使用分析（待验收）

- `GET /portal/analytics`：活跃员工、调用量、成功率、员工评分（赞踩）、热门应用、每日趋势、环比、席位指标与“按月活跃”超额提示，口径写在代码与页面；管理端概览卡片接真实月度值；新增员工对回答的赞 / 踩。
- 已知限制：内存汇总；计费周期按自然月近似；评分不按应用拆分。验证见任务文件完成记录。

### T-145 员工个人中心（待验收）

- 个人资料（名称 / 职位 / 默认应用）、个人记忆（查看、员工开关、删除全部；管理员或员工任一开关关闭都停止写入与注入）、任务通知开关、修改密码（失败计数与锁定、结束其他会话）；全部挂席位校验与管理员开关。
- 已知限制：无回答风格；任务通知开关尚未影响任何通知；登录方式固定为本地账号。验证见任务文件完成记录。

### T-144 员工端 AI 应用库（待验收，仅对话模式）

- `GET /portal/me/app-library`（搜索、分类筛选、推荐置顶、分类标签）与 `GET /portal/me/apps/{id}`，沿用唯一的 `visible_apps`；应用库页与“进入应用并预选”；应用库开关关闭 403，对话页的应用选择器不受影响。
- 已知限制：表单（form）模式未做，依赖 T-064 / T-075；无收藏 / 最近使用。验证见任务文件完成记录。

### T-143 员工端对话与项目（待验收）

- 员工对话走真实运行（线上冻结版本、OC 管线、Langfuse、用量，`source=portal`），SSE 流式；员工自己的对话 / 项目（重命名、置顶、移入项目、软删除、搜索），管理端会话列表排除门户对话；项目 / 置顶 / 搜索受门户设置开关约束；应用下架 410、历史只读或隐藏；所有接口挂 `require_portal_seat`。员工端界面：对话页、侧栏置顶 / 最近、项目、搜索。
- 已知限制：开发库模型为 mock，真实模型待供应商 Key 复验；没有回答风格参数（未做假控件）；流式不支持断线续传；连接型应用来源待 T-075。验证见任务文件完成记录。

### T-148 员工端附件（已完成，语音延期）

- 附件上传 / 删除接口、PDF / DOCX / TXT / Markdown 白名单、10 MB 上限、每消息最多 5 个、真实 ClamAV 扫描、租户 + 员工隔离、`storage_gb` 配额、随消息关联与历史回显、保留期清理、关闭上传开关 403、审计均已实现。迁移 `0095_portal_attachments`（可降级）。
- 验证：Ruff；`test-postgres.sh` 迁移升降级 / check 与 **2043 项全量通过（497.670s）**；`test_portal_chat` 40 项（附件 8 项）与 PostgreSQL 附件并发 2 项；前端 tsc / lint / build / i18n；真实 DOCX / PDF / TXT / Markdown 解析、本地对象存储、真实 ClamAV clean / EICAR 验证通过。`style:check` 仍报 `App.css` 5 处既有 px 字号（非本任务改动）。
- 已知限制：语音输入按 2026-12-01 调整延期，麦克风入口保持“即将开放”；S3 未连真实服务；PDF 扫描件 / 纯图片不支持（未接 OCR）；前端保留 12 条既有 lint warning。验收中顺带补上 `/portal/me/model-config/notice` 的席位校验并清理 3 处既有 Ruff 问题。详见任务文件完成记录。

### T-151 员工端门户席位校验与开通申请（待验收）

- `require_portal_seat`（403 `portal.seat_required`）+ `visible_apps` 对无席位返回空；测试枚举 `/portal/me/*` 保证新增员工端接口都挂上。`GET /portal/me/seat`（状态、最近登录、首次访问自动分配，并发安全）、`POST /portal/me/seat/request`（≤ 200 字、幂等、通知审批人）；员工端无席位页 / 待审批页（中英文）与自动轮询。
- 已知限制：外壳不会在会话中途自动感知席位被回收（下一次接口 403，刷新后生效）；对话 / 项目 / 应用库 / 个人中心接口在 T-143 / T-144 / T-145。验证见任务文件完成记录。

### T-150 AI 门户 · 门户成员与席位分配（待验收）

- 部门规则 + 手动 / 自动分配 + 排除标记，容量以 T-149 的可分配上限为准，超限整批回滚（409 `portal.seats_exhausted`）、宽限内提示；申请通过 / 驳回、闲置回收（一键 + Worker 每日）、审计、90% 通知、配额计数器 `portal_seats`；租户侧“门户成员”页签与应用管理页席位卡片。PostgreSQL 并发测试覆盖单人 / 批量分配不超额。
- 已知限制：员工端申请与席位校验在 T-151；不对接企业目录同步；成员列表内存分页。验证见任务文件完成记录。

### T-149 平台授予 AI 门户席位权益（待验收）

- 门户席位授予（计费模式 指定用户 / 按月活跃 / 全员不限，席位数，超额策略 硬限制 / 宽限 5% / 10%）随订阅快照保存，套餐默认值在平台套餐定义里；迁移 `0045` 回填历史快照；合同变更产生新快照并写平台 + 租户审计（前后值）。租户侧只读（订阅与用量接口带出 `portal`）；平台租户创建 / 编辑表单与套餐页可编辑。
- 已知限制：已分配数与告警、降级确认、平台健康度显示等待 T-150；按月活跃不计量；平台侧没有独立租户详情页，两类席位分列显示在租户列表。验证见任务文件完成记录。

### T-142 员工门户外壳与员工身份（待验收）

- 内置角色 `employee`：无任何控制台权限、不占控制台席位（成员与邀请都不计）；席位已满仍可新增员工，员工改为控制台角色时检查席位（409 `plan.quota_exceeded`）。新依赖 `get_console_membership`，审批与环境接口原先对任何租户成员开放，现在员工 403；测试枚举全部依赖租户成员的路由，员工只能访问 `/portal/me/*` 与通知。
- 前端 `/portal/*`：独立懒加载 chunk 与 `portal-` 样式；登录页（邮箱密码）、侧栏（按门户设置显示搜索 / 项目 / AI 应用 / 置顶 / 最近）、账号菜单（个人中心；仅有控制台权限时显示“返回管理端”；退出登录）、首页问候与输入区、桌面 / 平板 / 手机抽屉响应式；`employee` 访问控制台地址重定向到 `/portal`；管理端“预览员工端”新标签页打开。
- 已知限制：对话发送、应用库、搜索、项目、个人中心页是“即将开放”空态（T-143 / T-144 / T-145）；登录方式配置与“未配置认证方式”提示等 T-146；门户席位校验等 T-151。验证：后端受影响模块 + 浏览器三宽度截图，详见任务文件完成记录。

### T-141 AI 门户 · 门户设置（待验收）

- `portal_settings`（迁移 0042）：品牌与默认体验、导航开关、会话能力、员工个人设置、下架历史处理；管理端“门户设置”页签；`GET /portal/me/config` 给员工端读取（只含品牌与开关）；`require_portal_feature` 让员工端接口在开关关闭时服务端 403。
- 验证：ruff；全量后端（含迁移升降级）；前端 tsc / lint / i18n / style / build；无头 Chrome 验证保存与刷新后保持。**员工端接口尚不存在（T-143–T-148 需挂上依赖）；`delisted_history` 仅存储。**

### T-072 MCP 连接（待验收）

- 通用 `capabilities` 表 + `mcp_connections`（迁移 0043）；能力目录页（Skill / MCP / API 三页签，现仅 MCP 可用）与 MCP 创建 / 编辑页；Streamable HTTP 客户端（直接建在 T-071 的安全 HTTP 客户端上）；认证 None / Bearer / OAuth 2.1（授权码 + PKCE，端点手填）；测试连接与工具对账；审批（“启用第三方 Skill / MCP”）与套餐权益；Worker 每 5 分钟健康检查（连续 3 次失败标记异常并通知，不自动停用）；挂载、候选与执行器 provider。
- 验证：ruff；全量后端（含迁移升降级）；前端 tsc / lint / i18n / style / build；**连过官方 MCP SDK 1.30 示例服务器**（列工具、调用）。**OAuth 只用模拟授权服务验证；运行时尚未调用（T-061）；真实 TLS 固定 IP 待验证。**

### 2026-11-11 需求变更：AI 门户席位（演进 PRD v1.1）

- 席位拆成**控制台席位**（原 `seats`，规则不变）与 **AI 门户席位**（平台按合同授予、租户分配给员工、员工端服务端校验），分别计量、计费、显示。
- 新增任务 T-149（平台授予门户席位权益）、T-150（门户成员与席位分配）、T-151（员工端席位校验与开通申请）；T-140、T-142–T-147、T-092、T-095、T-100、T-102 补充变更说明。`employee` 不占控制台席位、使用门户需门户席位。

### 2026-11-11 修复：Worker 主循环被用量同步错误卡死

- 现象：开发环境所有后台任务停止执行。根因两层：① `usage.sync` 遇到已删除租户的 LiteLLM 花费记录，写 `usage_records` 触发外键错误；② `execute_job` 出错后先读任务字段再回滚，失败状态的会话让第二个异常逃出执行器，主循环每轮都失败。
- 修复：用量同步只统计仍存在的租户（其余标记已读、计入“无法归属”）；`execute_job` 出错先回滚、再记录失败。新增两项测试（已删除租户的花费、handler 弄坏会话只让自己的任务失败），撤掉修复会复现原错误。全量 863 项通过；开发环境 worker 重启后恢复处理任务。
### T-074 Skill：上传、安全检查与运行时加载（待验收）

- `platform_skills` / `skills`（迁移 0044）；上传 .zip / .skill / .md（≤ 20 MB、安全解压）、四项检查（Worker 逐项，脚本不执行只提示）、未通过不可启用不可挂载、通过后提交审批；平台内置 Skill（转人工、情绪识别、多语言回复）各租户只读可停用 / 复制，平台后台可维护；运行时按需加载工具 `skill:{能力ID}`。
- 验证：ruff；Skill 31 项 + 能力相关模块重跑；前端各项检查；无头 Chrome 上传与检查。**发现并记录：开发环境 Worker 主循环被一个已删除租户的用量同步错误卡住，所有后台任务停止（T-011 需修）；修复了 `beework.capabilities` 冷启动循环导入。**

### T-075 流程连接：Chatflow / Workflow 连接（已完成，有条件）

- `flow_connections`（迁移 0049）；能力页 Chatflow / Workflow 页签；来源为本平台已发布画布（native）或 Dify 应用（dify）；Dify 调用经受控出口，API Key 加密、只显示掩码；画布停用 / 删除 → 连接“失效”，引用方配置检查提示；挂载、候选列表、`connection:{id}` 工具已注册，智能体可把连接作为工具调用。
- 验证：ruff；PostgreSQL 迁移升降级 + `alembic check`；`test_flow_connections` 23 项新增 + 继承 40 项；前端 tsc / lint / i18n / style / build。**未连过真实 Dify（缺应用 API Key）；本平台画布的运行时在 T-062–T-064 之前不能被调用（返回 `tool.flow_runtime_unavailable`）。**

### T-073 API 插件（已完成，有条件）

- `api_plugins`（迁移 0050，叠在 T-075 的 0049 之上）；OpenAPI 3.0 / 3.1 与 GraphQL SDL 解析为工具（外部 `$ref` 拒绝、行号报错）；认证含无 / API Key / Bearer / OAuth 客户端凭证（令牌加密缓存与刷新）；调用经受控执行器且限定插件自己的主机；测试调用写操作需二次确认；满足“规范 + 测试成功 + 勾选工具”后按审批策略启用；可挂载到智能体并作为工具提供给模型。
- 验证：ruff；PostgreSQL 迁移升降级 + `alembic check`；`test_api_spec` 20 项、`test_api_plugins` 45 项；前端 tsc / lint / i18n / style / build。**未连过真实第三方 API（只用 mock 传输）。**

> **2026-11-12 架构调整**：运行时改为 L2 JEV + L3 Agent + 统一能力注册中心，Dify 为流程引擎，自研画布取消（T-062–T-065 取消、T-058 由 T-161 取代、T-060 待 T-169 下线、WhatsApp 暂缓）。新增任务 T-160–T-169，见 [`architecture-runtime-v2.md`](./architecture-runtime-v2.md) 与任务看板。下面各节中关于画布的“进度”以此为准。

### T-169 下线自研画布（已完成）

- 自研画布取消（2026-11-12）：移除“流程画布”导航与页面、`/api/v1/agents*`、`agent_service`、`agents` / `flow_versions` 表（迁移 0051：有未删除的画布时拒绝并报数量，设 `ZHIDECK_DROP_FLOW_CANVAS=1`（兼容 `BEEWORK_DROP_FLOW_CANVAS=1`）确认后才删；同时清掉画布的引用记录与 `flow_connections.flow_id`；可降级）；流程连接去掉 `native` 来源（遗留的 native 连接显示为失效，可改成 Dify 连接；这是 T-163 第 1 项的一部分，已在此完成）；`agents:*` 权限码保留为已弃用（角色矩阵不再显示）。
- 验证：ruff；PostgreSQL 迁移升级 → `alembic check` → 降级 → 升级；迁移测试 4 项（有 / 无活画布、确认后删除与引用清理、降级重建）；前端 tsc / lint / i18n / style / build；全量后端。
- **开发库里如有画布数据，执行迁移前要先确认丢弃**（见上）。

### T-164 Skill 执行器：步骤编排与依赖解析（已完成）

- 迁移 `0095_skill_workflow`：`skills.workflow`（规范化后的 `skill.yaml`，解释型为 NULL）与 `skills.workflow_writes`（任一步骤为写操作，检查时按注册中心重算）；`tool_invocations.skill_id` / `step_id`（每步调用记录带上 Skill 与步骤）。可降级。
- 包内 `skill.yaml`（与 `SKILL.md` 同级）声明 `inputs` / `uses` / `steps` / `output`；安全检查新增第 5 项“步骤编排”（结构、DAG、表达式，以及 `cap:` 引用必须是本租户注册项），失败则不可用。`call` 必须出现在 `uses`；步骤只做 DAG，不做条件分支和循环。
- 执行：按依赖分层，同层并行（并发上限 4）；每步经 T-071 受控执行器调用，白名单是 `uses` 解析出的工具（不放宽智能体的挂载范围），写操作在 Skill 层一次性确认；`fail` 终止并返回失败步骤，`skip` 输出为空并继续，`retry` 依赖注册项超时/重试策略；整次执行受运行截止时间与取消检查；每步一个 `skill.<name>.<step>` span，记录不含参数与输出。步骤型 Skill 在注册中心以 `input_schema = inputs`、`writes = workflow_writes` 出现，可被路径 A / L3 调用。
- 前端：Skill 详情新增只读步骤列表与“试运行”（输入 JSON、逐步状态/耗时/输出摘要、写操作二次确认）；检查进度按实际项数显示。
- 验证：ruff；PostgreSQL 升级 → `alembic check` → 降级到 0094 → 升级；全量后端 2065 项（1 项 `test_portal_seat_check` 为 main 上已有的失败，与 T-164 无关；3 项跳过），其中 `test_skill_workflow` 36 项（含 DAG / 并行 / 越权 / 表达式 / 输出上限 / 写确认 / 试运行 / 受控执行器调用）与 `test_skills` 31 项、`test_capability_registry` 23 项均通过；前端 `tsc -b` / lint（0 error，12 条既有 warning）/ build、`i18n:check`；`style:check` 仅报 `src/App.css` 5 处 main 上已有的 px 字号。
- 遗留：`on_error: retry` 目前复用注册项的重试策略，没有额外的步骤级重试；试运行会真实调用被引用的能力（写操作需确认）；未连真实第三方 MCP / API 引擎验证步骤型 Skill。
- 2026-12-02 第 2 轮返修：新增 `0096_merge_skill_attachments` 合并 T-164 / T-148 的 `0095_*` 双 head；`ToolContext` 共享调用序号分配器，移除步骤级硬编码 retry，`on_error: retry` 交给 T-165；`parse_workflow` 增加 JSON 值 / 循环引用 / 深度校验；`check` 拒绝不可执行 `uses`；写确认 payload 增加实际写步骤与参数，试运行使用 `trace_run` 并继承 `allow_unavailable`；前端修正 `skipped` 样式、删除死代码。验证：ruff；`alembic heads` 单一；`./scripts/test-postgres.sh` 迁移升降级 + 全量 2085 项 OK；定向 96 项；前端 tsc / lint / build / i18n 通过，`style:check` 仍仅 5 处既有 px。状态改为待复验。遗留：聊天内写确认恢复未实现。
- 2026-12-02 第 3 轮：按确认方案保留 `langgraph==1.2.22` / `langgraph-checkpoint==4.3.2`，加入兼容的 `langgraph-checkpoint-postgres==3.2.1` 与锁定传递依赖 `psycopg-pool==3.3.3`，无需升级或降级 LangGraph。新增独立 `langgraph` schema 的 PostgreSQL saver；图通过 `interrupt()` 暂停，确认后用 `Command(resume=True)` 续跑 checkpoint continuation；拒绝、完成、失败和取消时清理 checkpoint。业务 `runs.pending_confirmation` 仅保存脱敏展示数据、状态、序号及调用序号，continuation 留在 checkpoint。新增可降级迁移 `0097_run_confirmation`；增加租户 API 与门户 API 确认 / 拒绝、门户恢复待确认状态和事件流续接；测试覆盖 PostgreSQL checkpoint 保存、同一工具调用恢复、后续调用序号、拒绝清理及门户确认隔离。修正阶段图拓扑断言，将 `await_confirmation` 作为非 OC 控制节点断言。
- 第 3 轮改动文件：`backend/requirements.txt`、`backend/requirements.lock`、`backend/migrations/versions/0097_run_confirmation.py`、`backend/src/beework/{api/jobs.py,api/portal_chat.py,api/runs.py,channel_chat.py,conversations.py,models/__init__.py,models/runtime.py,run_confirmation.py,runtime/checkpointer.py,runtime/compiler.py,runtime/errors.py,runtime/executor.py,runtime/route_stage.py,runtime/tool_runtime.py,schemas/portal_chat.py,schemas/runs.py,skill_service.py,tools/executor.py}`、`backend/tests/{test_agent_runtime.py,test_portal_chat.py,test_runtime.py}`；前端 `frontend/src/{App.css,i18n/en/portalApp.json,i18n/en/testing.json,i18n/zh-CN/portalApp.json,i18n/zh-CN/testing.json,pages/assistants/TestConsole.tsx,pages/assistants/runStream.ts,portal/PortalChat.tsx,portal/portal.css,portal/portalContext.tsx}`。本记录与看板更新在 `docs/tasks/README.md`、本任务文件和 `docs/development-status.md`。
- 第 3 轮验证：Ruff 0.14.0 全后端通过；PostgreSQL `upgrade head` → `alembic check` → `downgrade base` → `upgrade head` 通过，全量后端 2091 项通过（0 failures / errors）；锁文件使用 `--require-hashes` 安装成功，worker 上下文可导入 saver。前端 `npx tsc -b`、lint（0 errors，12 条既有 warning）、`i18n:check`、production build 与 `test:renderer` 通过；`style:check` 仍仅报告 `App.css` 5 处原有 px 字号；`git diff --check` 通过。
- 前端设计验收沿用现有聊天确认样式和中英文 i18n；尚未在浏览器实测确认态、拒绝态、恢复态、多视口 / 缩放与键盘焦点，需验收阶段检查。未连真实第三方 MCP / API 引擎。
- 环境限制：`docker compose build api worker` 因 Docker Desktop 无法在非交互会话访问 macOS 钥匙串而失败；全量测试和 worker 依赖检查改在一次性容器中挂载仓库锁文件并按哈希安装，验证通过。当前常驻 worker 镜像尚未重建，需在钥匙串可访问的环境重建后再验 worker 服务。
- 当前状态：待验收。遗留：真实第三方 MCP / API 引擎未验证；浏览器 UI 验收未做；容器镜像重建受本机钥匙串限制。

- 2026-12-02 第 4 轮返修：确认绑定当前操作序号，陈旧请求返回 409。取消状态与审计提交后清理 checkpoint。Ruff、独立 PostgreSQL 迁移升降级及 2093 项全量回归、110 项定向回归、前端类型检查 / lint / 构建 / i18n / renderer 通过。常驻镜像重建仍受钥匙串限制，浏览器与路径 A 端到端验收待复验。

- 2026-12-02 第 5 轮本地复验：110 项定向回归通过。R4-1、R4-2 均通过复验。R5-1 控制台确认未校验运行来源和发起人，转返修。GitHub 认证失败，未核对远端分支。

- 2026-12-02 第 6 轮返修：控制台确认和待确认取消限制到发起人自己的调试与版本试跑。PostgreSQL 迁移升降级、2095 项全量、112 项定向、Ruff 和前端类型检查 / lint / 构建通过，转待复验。

- 2026-12-02 第 7 轮：R5-1 及 146 项定向复验通过。路径 A 以注入分类结果调用实际步骤型 Skill 成功。API / Worker 新镜像构建与导入、独立 Worker 连接 PostgreSQL 恢复点存储通过。浏览器、真实模型路径 A 和常驻服务仍待验收。

- 2026-12-02 第 8 轮：新镜像常驻 API / Worker 健康检查通过，真实 Gemini 经 LiteLLM 跑通路径 A 和实际步骤型 Skill。门户、控制台确认、拒绝、续跑通过 HTTP 走查。浏览器控制服务不可用，页面交互仍待验收。

- 2026-12-02 第 13 轮验收：开发负责人确认门户与控制台浏览器交互手工验收通过，R7-1 关闭，T-164 标记已完成。Codex 未能独立操作浏览器，具体手工步骤未记录。

### T-160 统一能力注册中心（已完成）

- `capability_entries`（迁移 0052）：七种注册项（MCP 工具、API 工具、Skill、Dify Workflow / Chatflow、子智能体、知识库），派生自各来源（flush 监听器在同一事务里重算），ID 稳定，来源拥有的事实被覆盖、注册中心独有的字段（意图描述与示例、可直达、直接返回结果、超时与重试）不受影响；状态读取时按来源计算；按智能体挂载范围可见与召回；子智能体与知识库在各自页面管理、不在能力目录里注册。能力页新增“注册中心”页签。
- 验证：ruff；PostgreSQL 迁移升降级 + `alembic check`；`test_capability_registry` 23 项；前端 tsc / lint / i18n / style / build。**超时与重试只存储与解析，执行侧在 T-165；召回只有关键词匹配。**

### T-161 L2 意图判断与路径 A / B（已完成，有条件）

- 取代 T-058。优先规则（关键词 / 正则）→ 注册中心召回 → 分类 LLM（JEV 先用普通 LLM，模型是设置项）→ 阈值 + 差距：高置信、唯一、允许直达、非写操作的能力直接调用（路径 A：Dify 应用 / `direct_output` 直接返回，其他结果一次模型调用整合；FAQ 直答），其余交给智能体（路径 B，带候选提示）。任何失败都回到路径 B，不让运行失败；路由记录里没有用户原文与参数值。编排页“意图判断”、规则编辑与测试、卸载前的引用提醒、发布检查 `route.rule_target_invalid`。无迁移。
- 验证：ruff；`test_intent_engine` / `test_intent_runtime` / `test_intent_config`；前端 tsc / lint / i18n / style。**页面未目视验收；JEV 专用模型未接入。**

### T-014 模型目录补全（已完成，有条件）

- **无新迁移**：核对迁移 `0009_platform_models` 已覆盖 PRD 3.14.2 的全部字段（区域、上下文窗口、最大输出、默认温度、RPM、降级模型、输入/输出扣点），无需补列。
- 降级（PLT-090 / PLT-092）：`model_catalog.py` 统一校验同类型同区域、目标未停用、无循环；保存后由 Worker 把降级关系写成 LiteLLM router 级 `POST /fallback`（实测可经 API 动态管理，不改 `config.yaml`），请求级 `fallbacks` 作为网关重启后的双保险；运行时按**当前**目录解析冻结快照里的模型别名，停用模型直接改用降级别名。
- 停用影响：`/assistants/model-options` 返回 `status` / `fallback_display_name`，智能体基础页标红「模型已停用，正在使用降级模型 X」；配置检查有降级时报 high、无降级时报 blocker。删除限制（PLT-093）：`DELETE /platform/models/{id}` 在有租户启用或被其它模型设为降级目标时 409，成功时写审计并入队 `gateway.delete_model` 清理 deployment 与 fallback。编辑弹窗新增「测试调用」（延迟 + 示例输出）与自定义删除确认。
- 验证：ruff 全量；PostgreSQL 一次性库上 `alembic upgrade → check → downgrade base → upgrade`；全量后端套件（修复 review 意见后重跑）**1285 项全部 OK**；`test_model_catalog_completion` 21 项；前端 tsc / lint / i18n / style / build；**连过真实本地 LiteLLM**（请求级 / router 级降级、租户虚拟 Key 权限，见任务文件「实测记录」）。`check_model_fallback_e2e.py` 完整模式与 `check_gateway_e2e.py` 未实跑：验收期间共享 Compose 栈的 api 服务未监听、LiteLLM 重启后持续无法就绪（详见任务文件「完成记录」与「遗留问题」）。

### T-008 邮件发送基础设施（已完成，待验收）

- 迁移 `0055_mail_deliveries`（可降级）：`mail_deliveries` 只存收件人掩码 + SHA-256 哈希、模板、语言、状态、错误、job_id、时间；正文与模板上下文不入库。`beework/mail.py` 的 `send_mail` 只入队 `mail.send`，worker 用 `SmtpTransport` / `ConsoleTransport` 渲染 Jinja2 模板并发送，失败沿 T-002 队列退避重试，`dead` 在平台「后台任务」页可见；同收件人同模板 1 分钟最多 3 封。
- 成员邀请与「重新发送」改为真实发信（SET-010）；平台创建租户勾选「立即发送开通邀请」时不再预设密码，改为给首位管理员发邀请、由其在链接里自行设置姓名密码（PLT-022）；平台新增「邮件投递」页（`/platform/mail`，`GET /platform/mail/deliveries` 仅平台管理员、收件人掩码）；`password_reset` / 通用通知模板为后续任务预留。
- 本地栈加 Mailpit（`127.0.0.1:8025`，Web UI 只绑回环；compose 默认 `MAIL_TRANSPORT=smtp` 指向它），`MAIL_*` 只进 `.env.example` 占位；`settings.mail_transport` 裸跑默认 `console`，不会误连外部 SMTP。
- 验证：ruff；PostgreSQL 迁移升降级 + `alembic check` + **全量 1251 项 OK**；前端 tsc / lint / i18n / build；`scripts/check_mail_e2e.py` 在真实栈上跑通「发信 → Mailpit 收信 → 链接接受邀请 → 管理员登录」。**生产 SMTP / 邮件服务商未连过**（外部条件仍缺），页面未做浏览器目视验收；频控为应用内计数、无跨实例锁；退订链接未做（规则未定义）。
- 附带修复既有测试 `test_retire_flow_canvas_migration.py`：head 前移到 0052+ 后，该测试停在 0051 就跑 `alembic check` 会失败，现改为 check 前升级到 head。

### T-029 助理提示词 AI 生成建议（已完成，有条件）

- **无新迁移**。`POST /api/v1/assistants/prompt-suggestions` 用当前环境默认对话模型经 LiteLLM 生成系统指令（中英模板按界面语言选），`source=debug` 计 1 点、30 秒超时、输出去 Markdown 围栏并截断 8000 字、成功写审计；结果只填「基础」页表单，保存草稿时写 `draft_config.prompt_ai_optimized`，概览基础配置卡片显示「AI 已优化」（AST-052）。规格写的「向导第 2 步」在 T-021 重构时已删除，按钮改放智能体「基础」页提示词字段旁，见任务文件「完成记录」。
- 验证：ruff 全量；PostgreSQL 一次性库 `alembic upgrade → check → downgrade base → upgrade`（`MIGRATE_EXIT=0`）；`test_prompt_suggestions` 11 项（假模型：截断、模板按语言、422 / 403 / 跨租户 404 / 504 / 502 / 配额 409 / 审计 / 草稿标记往返）；前端 tsc / lint / i18n / style / build；全量后端套件 1248 项（本任务 11 项全 ok，3 项流式用例补 Valkey 后重跑通过，1 项 0051 迁移用例在纯 main 基线上同样失败，见任务文件「完成记录」）。**未连过真实第三方模型；`check_gateway_e2e.py` 未实跑**（共享 Compose 开发库被并行分支迁移推进导致 api 服务启动失败，隔离栈 API 未监听；与 T-014 记录的问题同类，详见任务文件「遗留问题」）。

### T-084 调用追踪（已完成；2026-11-25 验收通过（有条件））

- **无迁移**。`GET /api/v1/traces`（来自 `runs` 表：智能体、渠道、状态 成功 / 错误 / 慢、来源 线上 / 调试 / 试运行 / 评测、时间、延迟下限；Trace / 运行 / 会话 ID 精确搜索；按智能体可见范围过滤，员工门户私有对话与平台管理员都看不到）与 `GET /api/v1/traces/{run_id}`（服务端按需读 Langfuse v2 observations 组装瀑布：开始偏移、耗时、状态、模型、Token、成本、脱敏后的输入输出；Langfuse 不可用 / 已过期时返回提示与 BeeWork 自己的运行事件时间线）。前端新增“调用追踪”页（侧边栏，`traces:view`）。
- 保留期：`traces.retention` 每日任务，保留天数 = min(套餐 `trace_retention_days`（缺省 标准 7 / 专业 30 / 企业 90），租户会话保留期)；先在 Langfuse 批量删除（`DELETE /api/public/traces`，实测可用）再清 `runs.trace_url` 并写审计，失败次日重试。
- 验证：ruff；`test_traces` 12 项；前端 tsc / lint / i18n / style / build；用开发库里一次真实对话的 trace 读取并组装（17 个 span）。**页面未目视验收；删除接口只用不存在的 id 试过；路径 A / B、能力调用链、按路径成本归 T-168。**

### T-168 路由追踪（追踪部分已完成，待验收；评测部分等 T-083）

- **无迁移**。路由阶段新增 span `l2.recall / l2.classify / l2.slots / path.a.<能力>`（Langfuse 里带 `oc.` 前缀）；调用追踪列表可按路径 A / B、转 B 原因、能力失败筛选；详情显示路由决策与能力调用链（次数、尝试、熔断，仅元数据）；`GET /api/v1/traces/route-summary` 给出近 N 天 A / B 占比、置信度、转 B 原因、失败的能力、按路径与按能力的成本；追踪页顶部有“路由概览”。
- 验证：ruff；`test_traces` 15 项、`test_intent_runtime` span 用例；前端 tsc / lint / i18n / style / build；开发库（PostgreSQL）真实租户汇总可用。**页面未目视验收；路由评测、阈值校准、发布门禁未做（等 T-083）。**

### T-041 渠道框架（已完成，待验收）

- **迁移 `0057_channel_framework`**。五种渠道类型的目录与平台启用 / 停用（`channel_types` 只存平台改动）、套餐决定可建类型、`ChannelAdapter` 与网站 / H5 / 开放 API 适配器（WhatsApp / 微信为通用适配器）、连接配置与加密密钥（掩码、留空保持）、发布前适配器校验、每次发布追加不可变快照（PostgreSQL 触发器）、按类型的接入代码、发布预览接口、`channels.health` 健康检查（3 次失败置“异常”并通知，异常时继续服务）。前端：渠道页两个页签、两步向导与实时预览、发布弹窗三个页签、平台“渠道类型”页。
- 验证：ruff；`test_channel_framework` 17 项；`test_channels`、`test_worker`；PostgreSQL 迁移升降级、`alembic check`、触发器用例；前端 tsc / lint / i18n / style / build。**页面未目视验收；组件选择、注入提示词、试跑（T-043 / T-059）、H5 / WhatsApp / 微信的运行时（T-044–T-046）未做；版本号沿用 v1.0 格式。**

### T-043 Widget 与组件库（已完成，待验收）

- **迁移 `0058_widget_components`**。简化 / 标准 JSON Schema 的解析与校验（供 T-059 与试跑）、4 个预置平台模板、租户组件库（复制、同步、版本、标签唯一、被已发布快照使用不可删）、渠道所选组件冻结进快照（改库后显示“有未发布修改”）、发布预览的组件差异 / 注入提示词 / 真实试跑；前端：组件库页签、共用的组件编辑器、内置渲染器（转义 + 链接限制）、向导选组件、平台“Widget 模板”页。
- 验证：ruff；`test_components` 25 项；前端 tsc / lint / i18n / style / build / `test:renderer`（XSS）；PostgreSQL 迁移升降级与 `alembic check`。**页面未目视验收；渲染器未打进网站 / H5 SDK，运行时解析、校验与降级属 T-059。**

### T-059 OC · 组件编排（已完成，待验收）

- **无迁移**。`oc.components`（开关缺省开、每轮 1–5、失败策略 文本 / 重试 / 丢弃、文本降级模板）；提示词函数与发布弹窗共用；运行时 `components` 阶段按会话所属渠道的**已发布快照**解析 `<标签>JSON</标签>`、校验、按 native / json / text / off 输出，超限与失败按策略处理，追踪只记标签 / 模式 / 问题；`widgets` 进入 `runs.output`、`done` 事件、开放 API 响应与 SSE；终端用户的组件操作以 `event` 回传为下一轮输入；OC 面板与注入预览；网站挂件渲染四种组件。
- 验证：ruff；`test_oc_components` 17 项；前端 tsc / lint / i18n / style / build；`scripts/check_widget_components.mjs`（jsdom）。**带组件的渠道不再逐字流式；没有用真实模型验证标签输出；未目视验收。**

### T-042 渠道体验继承（已完成，待验收）

- **迁移 `0059_tenant_channel_styles`**。四层体验（平台 / 租户 / 智能体 / 渠道）与合并函数（每项带来源）；各层只存差异，按类型校验；快照冻结每个适用项的合并结果，上层改动让渠道显示“有未发布修改”而线上不变；统一的体验编辑器与四个入口。
- 验证：ruff；`test_experience` 16 项；前端 tsc / lint / i18n / style / build；PostgreSQL 迁移升降级与 `alembic check`。**页面未目视验收；网站挂件仍只用主色 / 名称 / 欢迎语，其余项等 H5 与各渠道运行时消费。**

### T-044 H5 渠道（已完成，待验收）

- **无迁移**。`/h5/{租户}/{路径}` 页面（与网站挂件共用 `widget.js` 的 H5 模式：全屏 / 底部抽屉，整页即对话）、`POST /v1/h5/session`（只接受本站 Origin）、`frame-ancestors` 只放行渠道的允许域名、路径租户内唯一（409）、接入代码为链接 + iframe；挂件开始消费 T-042 的体验项（圆角、主题、左下角、流式、表格、卡片 / 表单开关）。
- 验证：ruff；`test_h5` 10 项；`scripts/check_h5_page.mjs`（jsdom）；前端 tsc / lint / i18n / style / build。二维码（`qrcode-generator`）与 Playwright 移动视口检查已补（真实 Chromium 的 iPhone 13 / Pixel 5 配置通过）；**未在真机 / Safari / Firefox 验证；子域名地址未做。** 顺带修复了 `delete_model` 对 LiteLLM 400 “not found in db” 的处理（此前新模型同步会失败）。

### T-087 事件总线与 Webhook（已完成，待验收）

- **迁移 `0060_webhooks`**。`emit_event` outbox 与 Worker 分发（订阅者接口留给 T-088）；已接入 `conversation.completed`、`approval.updated`、`assistant.published`、`usage.threshold`；Webhook 端点（公网 https、签名密钥加密且只显示一次）、HMAC-SHA256 签名投递、1 / 5 / 30 分钟再每小时的重试（24 小时）、投递 ID 不变、连续 24 小时失败自动停用并通知、最近 100 次记录、测试 / 重发 / 轮换；设置 → Webhook 页；`docs/webhooks.md` 的验签示例。
- 验证：ruff；`test_webhooks` 26 项（含直接运行文档里的验签代码）；前端 tsc / lint / i18n / style / build；PostgreSQL 迁移升降级；真实 Worker 分发。**没有向真实公网端点投递过；`handoff.requested` 等 T-081；页面未目视验收。**

### T-088 通知规则（已完成，待验收）

- **迁移 `0061_notification_rules`**。12 个通知事件（中英文文案）与总线事件映射；规则（邮件 / Slack / 短信 / Webhook × 实时 / 每小时 / 每日汇总）；发送时才解析接收人（角色指当前持有者，限本租户）；汇总合并同一规则的事件；Slack 地址加密且只显示掩码；新增发出点：渠道异常、MCP 异常、账号锁定、护栏命中、密钥即将过期（新每日任务）；设置 → 通知规则页。
- 验证：ruff；`test_notification_rules` 23 项；前端 tsc / lint / i18n / style / build；PostgreSQL 迁移升降级；真实 Worker 走完 `dispatch → send → mail`。**短信只有接口（没选服务商）；开发栈 Worker 缺 SMTP 配置，邮件只在日志里；页面未目视验收。**

### T-093 登录安全、MFA 与个人资料（已完成，待验收）

- **迁移 `0062_login_policy_mfa`**。租户登录安全设置（MFA 三档、密码策略、无操作超时、IP 白名单，多企业取最严，白名单按企业逐请求检查并发安全事件；强制 SSO 待 T-091）；TOTP 两步验证（RFC 6238、重放保护、10 个只存哈希的恢复码、猜码锁定）；登录第二步与受限会话（未绑定 MFA / 密码过期时先去个人资料页）；个人资料（姓名、改密并让其他会话退出）；设置 → 登录安全、个人资料页、登录页第二步。
- 验证：ruff；`test_login_policy` 28 项；前端 tsc / lint / i18n / style / build；PostgreSQL 迁移升降级；真实 API 上的两步登录全流程。**强制 SSO 不能开启；没有重置他人 MFA 的入口；没用真实验证器 App 扫过；页面未目视验收。**

### T-080 实时会话、反馈与质量分（已完成，待验收）

- **迁移 `0063_conversation_quality`**。实时会话列表（搜索、智能体多选、时间范围、渠道、状态条、顶栏环境、10 秒刷新）、侧栏预览（最新问题与各阶段耗时）、会话详情（对话、调用链、用户信息、元数据、用户记忆可逐条删除、查看者脱敏）；赞踩反馈（网站 / H5 / 开放 API）与 CSAT；会话结束后自动质量分（暂定算法：模型对理解 / 有据 / 解决各打分，等权，提示词与权重可配置，一会话评一次）；回填助理汇总的月会话量。
- 验证：ruff；`test_live_conversations` 22 项；jsdom 检查；真实栈 e2e；前端 tsc / lint / i18n / style / build；PostgreSQL 迁移升降级。**质量分没有用真实模型打过；人工介入 / 标注 / 加入评测集 / 导出等入口等 T-081 / 082 / 083 / 086；页面未目视验收。** 修复了 Worker 在全新进程里循环导入的启动问题。

### T-082 会话标注（已完成，待验收）

- 迁移 `0072_conversation_annotations`、`0073_annotation_asset_links`。会话和智能体回复可打“正确 / 回答错误 / 不安全 / 缺少知识”标签，支持备注、标注人、待处理 / 已解决状态，以及搜索、状态、标签和智能体筛选；详情页可直接标注、解决和删除。
- 缺少知识可生成指定知识库的 FAQ 草稿并保持草稿状态；回答错误、不安全可生成对应智能体测试用例；资产生成后标注自动解决且重复生成幂等拦截。
- 验证：ruff；前端 `tsc -b`、lint、build；PostgreSQL 迁移升降级、全量测试。**未目视验收前端；未真实连通 Dify 或真实供应商判定；标注汇总接入 T-085 后仍待做。**

### T-085 工作台真实指标与助理表现报告（开发中）

- 迁移 `0079_dashboard_metrics`；实现租户时区、日汇总、工作台、报告及智能体概览指标。定向测试和前端构建通过，浏览器已打开工作台和报告。
- 2026-11-23 隔离 PostgreSQL 全量 1,840 项中 3 项跳过、其余通过（随后仅补充测试，dashboard 定向 21 项通过）；迁移升降级和 `alembic check` 通过。模拟数据下实际 CSV 下载与浏览器跨日、问候语和历史组织筛选验证通过；一年数据的 overview / report 无并发负载 P95 分别为 154.7 / 72.6 ms，不代表生产负载或其他接口性能。
- 历史指标若无法确认组织归属，仅在未按组织筛选的租户级视图中展示；旧响应耗时无法重建时显示无数据。迁移 `0083_dashboard_history` 回滚时归档不兼容数据并冻结汇总写入，重新升级后恢复；维护影响及验证情况详见任务记录。
- 延迟用量会增量更新历史汇总，批量结束会话按统一顺序获取日期锁；定向测试与 PostgreSQL 并发回归通过。工作区已有的导入排序修正使全仓 Ruff 通过；5 并发筛查发现 overview 性能波动，优化后仍有一次超标，不能认定稳定达标。额外样式检查有 5 处既有字号问题。详细限制见 [T-085 任务记录](./tasks/T-085-dashboard-reports.md)。
- 优化后全量回归及迁移升降级、`alembic check` 通过：1,841 项中 3 项跳过、其余通过；一年数据无并发 P95 为 overview 144.6 ms、report 61.5 ms。并发性能未稳定达标，任务继续保持开发中。

## 4. 下一步

**优先线（2026-10-28 起）**：先做“闭环切片”——T-010a → T-020 → T-025 → T-026 → T-054a → T-056a，见 [`tasks/README.md`](./tasks/README.md)“闭环切片”。知识检索用 `Retriever` 协议 + 桩实现，**未接真实 RAGFlow**，桩存在期间不得把知识问答记为完成。

开发任务已全部拆分到 [`tasks/README.md`](./tasks/README.md)：试点版 V0.1 共 22 个任务，V0.2 / V0.3 / V1.0 共 70 个任务（含依赖、外部条件、推荐并行批次、开发负责人的可逆决定与待产品确认事项）；其中 T-106（平台角色分权）等待产品决策；多租户已决定 V1.0 只做共享隔离，T-127（增强/独享隔离与多区域）延后到 V1.0 之后。需要用户提供的外部条件：

1. 首发模型供应商 API Key（至少 1 个对话模型；T-025/T-027/T-028 的真实调用验收需要）。
2. （已提供）Dify Cloud 知识库 API 密钥，已写入 `.env`；RAGFlow 不再作为依赖。

## 5. 交接记录

```text
更新时间：2026-10-22
完成的 PRD 条款/功能：PRD 矛盾修正（环境命名、GLB-068、GLB-007）；PER-004；PLT-050–053 首版；RUL-004；6.1 审计员模型权限；LiteLLM 网关同步与连通测试；RAGFlow/Langfuse 客户端与状态检查；开发计划修订（引擎接入方式、MVP 切线、遗漏功能归属、前移依赖、阻塞决策）
改动文件或迁移：backend/src/beework/api/*（由 routes.py 拆分）、tenant_access.py、tenant_lifecycle.py、gateway_sync.py、model_testing.py、integrations/*；迁移 0011_lifecycle_and_staging、0012_gateway_sync；frontend/src/pages/*（由 App.tsx 拆分）；compose.yaml（litellm、litellm-db-init）；config/litellm/config.yaml；scripts/test-postgres.sh；.github/workflows/ci.yml
数据/API/界面状态：见第 3 节
授权与审计覆盖：生命周期发起/执行/驳回、模型测试均写审计；平台对租户的操作双写
验证命令和结果：见第 3 节「本轮验证记录」
仍未完成/已知限制：见第 3 节各「未完成」与第 4 节
下一项及其依赖：第 4 节
```

## 6. 持续适用的约束

- 模块化单体控制面；Worker 独立进程；第三方引擎（LiteLLM、RAGFlow、Langfuse）只经 HTTP API 接入，不读写其内部存储，业务事实以 BeeWork PostgreSQL 为准。
- 新租户资源必须服务端强制 tenant scope；RAGFlow dataset、LiteLLM team/key 按租户（及环境）划分，检索只传入有权使用的 dataset。
- 已发布执行配置使用不可变版本/快照；并发修改需冲突检测。
- 所有权限在后端逐资源、逐操作检查；前端隐藏菜单只是体验层。
- 模型、Embedding 请求统一走 LiteLLM；浏览器不持有供应商或网关密钥。
- 新迁移的 revision ID 不超过 32 个字符（`alembic_version.version_num` 是 `varchar(32)`）。
- 加租户行锁使用 `api.common.lock_tenant`（`FOR NO KEY UPDATE`），不要再用裸 `with_for_update()` 锁 `tenants`。
- 每次修改前先看 `git status --short`；未经用户要求不提交。

### T-121 对象存储适配与上传病毒扫描（已完成，待验收）

- **迁移 `0064_upload_scan`**；新增依赖 boto3。`ObjectStore` 接口（本地 / S3 兼容），键 `tenants/{tenant}/{domain}/…`（旧键仍可读），租户绑定的签名下载链接；`MalwareScanner` + clamd 实现，被感染的知识库文件与 Skill 包隔离（不可下载、不交给知识引擎、不进安全检查），扫描器不可用时按配置阻塞或跳过；可选 `clamav` compose profile；文件类型校验集中到 `file_types.py`。
- 验证：ruff；`test_object_store`（含 EICAR、跨租户链接、离线真实 boto3 客户端）与 `test_skills` 一项。**S3 与 ClamAV 没有连过真实服务；旧文件没有补扫描；按规则的过期清理没做。**

### 本地常驻栈关闭 ClamAV（2026-12-11）

- 本地 Compose 保留 `clamav` profile，API 和 Worker 默认使用 `MALWARE_SCANNER=off`。显式关闭扫描时，门户附件仍可上传和随消息使用，并将扫描状态记为 `skipped`。启用扫描后，门户继续拒绝被感染或未完成扫描的附件。
- 隔离 Compose 中的真实附件上传返回 HTTP 201，扫描状态和 API 日志均确认跳过，删除返回 HTTP 204。Ruff 0.14.0、后端定向测试 89 项、PostgreSQL 迁移升降级和全量测试 2,379 项，以及前端 tsc、lint、build 均通过。

### T-120 KMS 信封加密与密钥轮换（已完成，待验收）

- **迁移 `0065_data_keys`**。`KeyProvider` 接口 + `local` / `vault_transit` 实现；每租户一把数据密钥（平台自己的密文用 `platform`），只以被包裹的形式存库；密文 `bw1.<密钥 ID>.<令牌>`，旧格式仍可读；全部密文字段已切换；后台重新加密（分批、可续跑、幂等）、主密钥轮换（只重新包裹）、租户密钥轮换、客户自有密钥名（预留）；`scripts/kms_admin.py` 与 `docs/kms-operations.md`。
- 验证：ruff；`test_kms` 17 项；后端全量 1629 项（sqlite 通过；PostgreSQL 仅 `test_webhooks` 读不到 `docs/` 一项与本任务无关的错误，迁移升降级通过）；真实栈 `check_open_api_e2e.py` 通过，开发库 52 条旧密文已全部迁移。**Vault / 客户自有密钥只用假服务验证；云 KMS 适配器未做；重新加密需手动触发。**

### T-123 平台可观测（已完成，待验收）

- **迁移 `0066_health_probes`**；无新增依赖。自带 Prometheus 文本导出（`metrics.py`）：API `/metrics`、Worker 9101 端口；请求 / 延迟（路由模板）/ 分租户（前 50 个）/ 任务 / 队列 / 依赖 / 首 token / 探测指标。JSON 结构化日志（`logging_setup.py`）固定带 `tenant_id / run_id / trace_id / request_id`，带密钥与内容字段脱敏；`X-Request-ID`。Worker 每 5 分钟合成探测写 `health_probes`。`config/prometheus` 告警与 SLO 规则、`config/grafana` 看板、Compose profile `observability`、`docs/observability.md`。
- 验证：ruff；`test_observability` 24 项；真实栈指标、日志与五项探测已核对。**没做：登录并发消息的旅程探测、Alertmanager、blackbox_exporter；Prometheus 规则没在真实 Prometheus 里评估过；生产 `/metrics` 必须放内网或设 `METRICS_TOKEN`；开放 API 请求的日志没有租户字段。**

### 邮件服务配置页（T-008 的后续补充）

- **迁移 `0067_mail_settings`**。平台后台“邮件服务”页：页面上配置 SMTP 服务器、端口、加密方式（STARTTLS / SSL / 不加密）、账号密码、发件人，保存后下一封邮件起生效，Worker 与 API 无需重启（每封邮件发送时读取）。页面里有“发送测试邮件”，可以先用未保存的填写内容测试，失败只显示安全的原因码。库里没有配置时仍用部署时的环境变量（`SMTP_*`、`MAIL_FROM`），保存后以库为准。
- 密码用 T-120 的信封加密存库，接口永远不返回密码，只返回是否已保存；已纳入密钥轮换登记。有账号但不加密的配置会被拒绝（防止明文发送密码）。保存与测试发送都写入操作审计，不含密码，收件人为掩码。
- 验证：`test_mail_settings` 12 项；真实栈（PostgreSQL + Mailpit）保存配置、发测试邮件、Mailpit 收到，填错服务器地址返回“无法连接邮件服务”且不会被保存。**没做：企业版租户自带发信服务器；没连过真实的第三方 SMTP 服务（只有 Mailpit）。**

### 智能体表单精简（2026-11-16）

- **迁移 `0068_assistant_categories`**：分类按用途重新划分为 客服 / 销售 / 内部协助 / 知识问答 / 其他，旧的“保险”（实为行业）并入客服；旧值仍可读写（旧版本与导出里可能带着）但不再提供选择。列表增加分类筛选（接口 `category`），卡片上的组织标签只在非根组织时显示，表格的组织列只在租户有多个组织时显示。
- 基础信息页：提示词框撑满卡片；移除“回答风格”和智能体级“备选模型”的入口（已设置过的仍然生效，并显示可清除的提示；降级由模型目录统一配置）；“可见范围”只在租户有多个组织时出现，文案改为“哪些部门的成员可以看到并使用”。
- 能力页：挂载能力的选择器直接显示在页面上，勾选后保存，不再藏在弹窗里。
- **没做**：运行时里智能体级备选模型的代码和回答风格的提示词拼接没有删除（只是隐藏入口），后续确认无人使用后再清理。

### FAQ 优先与组件编排默认关闭（2026-11-16）

- **FAQ 优先直答不再依赖意图判断，也不能关闭**：智能体挂载了知识库时，运行时先在这些知识库里找有把握的 FAQ，命中就直接作答（不调用模型），没命中才继续后面的步骤（意图判断开着就走意图判断，否则交给模型，检索仍是先 FAQ 再文档）。意图判断页里“FAQ 直接回答”的开关已移除；`oc.intent.faq_direct` 键保留但不再起作用（已保存的配置仍能加载）。知识库的“直接作答”逐个开关也不再影响 FAQ 直答。能力页在挂载了知识库时显示一行说明。**这改变了线上行为**：挂载了含 FAQ 的知识库的智能体，命中后返回的是 FAQ 原文。
- **组件编排默认关闭**，并且在工作区还没有任何组件时从编排菜单和概览里隐藏（有组件后出现，需要自己打开）；副标题改成“让回复可以带卡片、按钮、表单”。已显式开启过的智能体不受影响。
- 基础信息页去掉“角色”（已有值的仍然生效，可清除）。

### 渠道体验与设置、门户默认智能体与重置密码（2026-11-16）

- **迁移 `0069_portal_default_agent`、`0070_password_reset_tokens`**。
- 渠道：列表里的“体验”改为在弹窗里和渠道对应的智能体直接对话；“设置”（原铅笔图标）打开全部设置，其中可进入“体验配置”（欢迎语、快捷问题等）。渠道第 2 步选了组件而智能体的组件编排没开时会提示。设置类子页面统一了布局（满宽、同样的间距）。
- 门户默认智能体：管理员在门户设置里选一个已发布的智能体；员工直接提问、不选应用时由它回答，选应用变成可选。聊天接口 `app_id` 可省略（续聊时沿用该对话原来的应用或默认智能体）。没有默认智能体时行为不变，仍须选应用。
- 邮件重置密码：登录页和门户登录页有“忘记密码”，邮件里的一次性链接一小时内有效、只能用一次，设置后所有会话退出并解除登录锁定；同一账号一分钟内只发一封，对未知邮箱的回应与已知相同（不泄露账号是否存在）。门户“成员”页每行有“重置密码”，只是给成员本人邮箱发链接，管理员看不到也不能设置密码。操作写入审计，不含令牌。
- 验证：`test_password_reset` 11 项、`test_portal_chat` 新增 4 项；真实栈（PostgreSQL + Mailpit）走通忘记密码、收邮件、重置、旧密码失效、链接不可复用。**没做：控制台“成员与权限”页的重置按钮；对 IP 的频率限制（现在只限每账号每分钟一封和邮件收件人限流）；SSO（T-091 / T-146 仍暂缓）；员工附件（T-148 附件已实现待验收，语音延期）。**

### 渠道“体验”改为试用、设置复用创建页（2026-11-16）

- “体验”是手机样式的试用窗口：用渠道实际生效的名称、颜色、欢迎语，生产环境运行已发布版本，开发 / 预发运行最新草稿；不带测试用例、追踪等控制，对话不保存。批量验证仍在智能体的“测试用例”。
- 渠道“设置”与“新建”是同一个向导。向导第 2 步补全了体验项（主题、圆角、入口形式、快捷回复、卡片、表格、表单、流式，逐项“继承 / 开 / 关”），并且编辑时不再丢掉已设置的这些项（之前向导只保存颜色、名称、欢迎语三项，会把其他覆盖值清掉）。原先“设置”里跳转到另一个体验编辑器的入口已去掉；该编辑器仍用于平台 / 租户 / 智能体层的默认值。
- T-131 中国大陆区域合规：待验收（分支 `task/T-131-china-region-compliance`，已合入 main）。区域改为北京（`cn_beijing`，迁移 0071）；模型备案（中国区域租户只能用已备案的区域内模型，降级模型同样受限）；AI 生成标识（平台可配文案 / 位置 / IM 前缀；网站 / H5 角标，开放 API `ai_generated` + `ai_label`，消息记录隐式标记）。**法规细则待法务确认；IM 渠道无运行时只有前缀函数；备案不接外部查询。**
- T-175 意图与路由设置回到各能力自己的页面：待验收（分支 `task/T-175-capability-routing-inline`，已合入 main）。能力目录去掉“注册中心”页签；意图描述 / 示例 / 直达 / 超时 / 重试改在 MCP、API 插件、Skill、流程连接、智能体、知识库各自详情页设置。仅前端，未在浏览器里逐页点过。
- T-176 渠道与组件的关联入口：待验收（分支 `task/T-176-channel-components-entry`，已合入 main）。渠道列表加“组件”列并可直达第 2 步；组件编排页每个渠道旁加“选择组件”。仅前端，未在浏览器里点过。
- T-177 FAQ 优先检索：待验收（分支 `task/T-177-faq-first-retrieval`，已合入 main）。先搜 FAQ，有命中就直接用、不再搜文档；FAQ 直答只搜 FAQ 数据集。仅后端，无迁移；相关 151 项测试通过，未跑全量。
- T-122 备份与恢复：部分验收（已合入 main）。已验收：WAL-G 备份、时间点恢复、加密、保留策略、手册、重建任务，实测 RPO 120 秒；RTO、真实存储、PG17、真实引擎重建拆到 T-174。原记录：WAL-G 基础备份 + WAL 归档 + libsodium 加密，时间点恢复与恢复到最新在本机 Docker 演练通过，**实测 RPO 120 秒**；第三方引擎重建任务 `dr_admin.py` 有 12 项测试。**RTO ≤ 4 小时未证明（演练只有 388 MB）、真实对象存储未连、演练用 PG16。** 详见 `docs/ops/`。
- 2026-11-15 验收：T-041、T-042、T-043、T-044、T-059、T-080、T-087、T-088、T-093、T-120、T-121、T-123、T-170、T-171 按验收标准逐条核对（对应测试 / 真实环境记录）后改为已完成，已知限制保留在各任务文件。T-084 仍差“真实 Langfuse 经页面看到完整瀑布”（页面未目视）；T-168 的路由评测与门禁依赖 T-083，未开发。
- T-170 套餐权益拦截：已验收（见上），（分支 `task/T-170-entitlement-enforcement`，已合入 main）。评测、多智能体、强制 SSO 三项已拦截并测试；人工转接、自定义域名、自带密钥因功能未做只登记；配额告警、订阅维护入口、隔离等级拆为 T-172 / T-173。
- T-171 智能体按租户继承的行业选择术语：待验收（分支 `task/T-171-assistant-glossary-industries`，已合入 main）。智能体可只选租户已继承的部分行业，默认全部；越权选择被拒；租户取消行业后自动收敛。

### 推荐问题（2026-11-16）

- 之前“推荐问题”只是智能体里的一个开关，渠道里的“快捷回复”也只是开关，没有任何问题内容，挂件、H5 和门户都不显示。现在由**智能体维护内容、渠道只控制显示**：基础信息页里是最多 4 条的问题列表，可手动添加，也可以点“AI 生成”（按名称、简介、提示词补满空位，不重复已有的，走默认对话模型、计入调试用量、写审计，只填表单、保存才生效）。
- 显示位置：网站挂件和 H5（同一个 `widget.js`）在欢迎语下面显示成可点击的按钮，点击即发送，发送后消失；门户的空对话首页按当前选的应用（或默认智能体）显示；渠道“体验”试用窗口一致。渠道的“快捷回复”开关关闭时都不显示；智能体把“推荐问题”关掉时也不显示。
- 渠道里的问题随**渠道发布**冻结进快照（和欢迎语一样，改了要重新发布渠道）；门户读智能体已发布版本里的列表。
- 验证：`test_question_suggestions` 7 项、`test_channels` 新增 2 项、`test_portal_chat` 新增 3 项；在 jsdom 里真实运行 `widget.js` 验证了显示、点击发送、点后消失、开关关闭时隐藏、旧快照兼容。**没做：渠道级单独覆盖一套问题；AI 生成没有在真实模型上跑过（单元测试用的是假模型）；H5 页面和门户界面没有在浏览器里看过。**

### 2026-11-16 使用反馈带来的调整与新任务

均已合入 main；只改前端的部分验证到 `tsc`、oxlint、`test:renderer`，**多数没有在浏览器里逐项点过**，需要使用者确认。

- **能力的意图与路由**（T-175）：能力目录去掉“注册中心”页签。意图描述、示例问法、回答方式、超时与重试在各能力自己的页面里设置（MCP 的每个工具、API 插件的每个接口、Skill、流程连接、子智能体）；知识库的描述兼作意图描述，示例问法在知识库设置页里一起保存。设置窗口改为桌面两栏；“允许 L2 直接调用 / 直接返回结果”两个复选框合并为一个三选一的“回答方式”，并按运行时真实行为隐藏无效项（知识库永不直连，写操作一律走智能体并确认，Dify 的直接调用一律原样返回）。后端字段与接口不变。
- **渠道与组件**（T-176）：渠道列表加“组件”列并可直达向导第 2 步；组件编排页每个渠道旁加“选择组件”。
- **渠道预览与体验**：预览和体验窗口按渠道类型呈现。网站是浏览器页面里的浮动聊天窗口和 💬 悬浮按钮（体验里点按钮可收起 / 打开窗口），聊天窗口样式与 `widget.js` 一致；H5 是手机框（全屏或抽屉）；WhatsApp、微信沿用普通聊天卡片。网站页面示意是一个带导航、首屏配图、卡片的企业官网，强调色取渠道主题色。
- **FAQ 优先检索**（T-177）：先搜 FAQ，有命中就直接用、不再搜文档；FAQ 直答只搜 FAQ 数据集。相关 151 项测试通过，未跑后端全量；直答路径里“只搜 FAQ”的那一行没有单独的运行时测试。
- **FAQ 页面**：列表由表格改为自适应的卡片行；新建 / 编辑改为桌面两栏窗口。
- **知识库设置页**：分区卡片（基本信息、索引、检索、意图与路由）、单列、底部固定保存栏；描述兼作意图描述；去掉右上角标签与“知识引擎”卡片。
- **其他界面修复**：智能体“渠道”页拆成渠道实例 / 渠道样式 / API 接入三个标签；版本对比对齐并重绘差异；体验配置的继承链改为不可点击的面包屑；Chatflow 连接页的复选框样式；控制台和登录页加了版权行，仓库加了 NOTICE 与 LICENSE 署名（LiZhi Li Zhi）。
- **开发库 / 环境**：删除了三个 Mail E2E 测试租户（含审计记录，临时关闭审计触发器后硬删，已恢复触发器）；合入 T-131 后开发库要执行 `alembic upgrade head`、重启 worker，否则出现缺列 500 和“运行时内部错误”（见 README）。
- **新任务（待开发）**：T-178 FAQ 按片段存放（Dify 里一个文档放多条 FAQ）、T-179 渠道可配置是否显示引用来源（对外渠道默认关，服务端生效）、T-180 知识库检索设置（Dify / RAGFlow 统一）与召回测试（设置页改版部分已先完成）。
- **未解决的观察**：知识库“产品与政策”的 FAQ 换问法时得分落在阈值 0.62 以下搜不到（原句 0.65–0.68 刚过线）；Dify 云对检索有频率限制（403）和偶发超时。可先调低该知识库的检索阈值、给 FAQ 加相似问法；根本做法见 T-180。
- README 已按现状重写。
- **平台租户管理页**：默认是“所有企业”列表，右上角“新建租户”；新建（`/platform/tenants/new`）和编辑（`/platform/tenants/{id}/edit`）是同一个表单页面，不再是列表上方的创建面板和编辑弹窗；保存或创建后回到列表。仅前端，接口不变；T-100（创建租户完整版）的其余部分仍待做。

### T-124 单机生产部署首个切片（2026-11-18，开发中）

- 新增与开发栈分离的 `compose.prod.yaml`，包含 Caddy TLS 入口、静态前端、API、Worker、一次性迁移 / 初始化、PostgreSQL、Valkey 与 LiteLLM。生产密钥无默认值，数据库、上传文件、证书与 Valkey 均使用持久化数据卷；API 和 Worker 只在迁移成功后启动。
- 新增幂等的首个平台管理员初始化、生产初始密码强校验、`.env.prod.example`、本地内部 CA / 正式域名两套 Caddy 配置、`scripts/check_prod_compose.sh` 和 `docs/ops/deploy.md`。占位密钥会被拒绝，已有普通用户不会被静默提升为平台管理员；正式域名冒烟测试校验证书，并透传 S3、Vault、ClamAV 等生产配置。修复渠道试用类型漏掉 `type` 导致生产前端无法编译的问题。
- 验证：生产 Compose 配置解析、Ruff、部署配置 6 项测试、前端类型检查 / oxlint / i18n / build、生产 Web 与后端镜像构建通过；从空数据卷启动隔离生产模拟栈，迁移、管理员初始化、API / Worker、静态前端、Caddy HTTPS 与健康检查通过，随后已删除测试容器和数据卷。**待完成**：Helm、单租户与计费开关、MCP stdio / 内网白名单、自定义域名流程，以及真实服务器和正式域名验收。

### 保险组件模板（2026-11-18）

- 平台 Widget 模板库新增“保险产品对比”和“家庭保障计划书”。前者复用 Comparison 展示多款产品的保障、赔付、等待期、除外责任与保费，并支持推荐、选择建议和免责声明；后者新增 Proposal 类型，按家庭成员展示险种、产品、保额、年交保费、小计、家庭合计、规划说明与操作按钮。两种模板均支持网站 / H5 原生渲染、IM 文本降级和开放 API JSON。
- 验证：组件后端 27 项测试、Ruff、前端组件渲染与 XSS / 中英文标签检查、`widget.js` 的 jsdom 渲染检查、TypeScript、oxlint、i18n 和生产构建通过；平台模板库已在 Chrome 目视检查。SQLite 全量 1753 项中，本次组件用例通过；另有一项既有 Webhook 文档路径错误（测试容器没有挂载 `/docs/webhooks.md`）。

### T-126 安全加固与供应链门禁（2026-11-18 开发；2026-11-25 验收通过（有条件））

- API、生产静态站和 Caddy 增加 CSP / HSTS / 防嗅探 / 防嵌入 / Referrer / Permissions Policy；H5 保留白名单 iframe 嵌入并使用完整动态 CSP。CI 增加锁定的 Python 与全量前端依赖审计、gitleaks、Trivy 密钥 / 许可门禁、API/Web 生产镜像漏洞扫描及 CycloneDX SBOM。
- 新增安全头与资源路由隔离清单测试：新的带路径参数租户/平台接口缺少隔离依赖会直接失败。补充威胁模型、渗透测试准备和第三方许可复核清单。
- Vite 构建期的 `picomatch` ReDoS 尚无上游修复，通过 advisory 级、带负责人和到期日的显式例外管理；其他新漏洞或例外过期均阻断，详见任务完成记录。
- 2026-12-08，任务 132：`main` 已运行 Trivy `v0.69.3`。文件系统扫描因低风险许可证命中而退出，本地分支已拆分密钥和许可证门禁。供应链 job 待 GitHub Actions 复验，诊断证据见 [T-126 返修记录](tasks/T-126-security-hardening.md#第-1-轮任务-132)。

### T-168 路由评测一致性与点数统计修复（2026-11-24，待验收）

- 分支 `task/T-168-route-evaluation-costs`：运行时与评测共享 FAQ 直答和分类候选过滤；评测保留优先规则、意图开关与参数校验，旧语义评测不能放行发布。保留 FAQ 路由用例，未命中 FAQ 时才分类，知识库不进入分类器。
- 新迁移 `0087_trace_usage` 保留网关账单的运行 / 能力 / Token 归属。路由概览增加已同步模型点数、路径 B 实际能力调用与未归属规划点数；不重复分摊，不按现价估算历史数据，未知账单显示“—”。
- Ruff、前端完整检查与真实 LiteLLM access-only E2E 通过；定向回归及独立浏览器点数展示通过。迁移升降级 / schema check 和 PostgreSQL 全量回归通过：1887 项，1884 通过 / 3 跳过，无失败。最后的 FAQ 账单与回退原因边界另行定向复验通过。真实 Dify / JEV 效果与 Langfuse 路径 A 仍待验收，详见任务记录。

### T-168 独立验收（2026-11-24，未通过）

- 对 `a21c664` 复查并复现：P1 评测遗漏低置信度改写，线上 A / 评测 L3 且通过；P2 仅规划器账单到账时，未到账子能力点数显示零。
- 评测 / 追踪 / 用量 66 项回归通过，但未覆盖上述边界。保留待验收，需修复后复验；真实 Dify / JEV 与 Langfuse 路径 A 仍待验收。未修改实现、未合入 main。

### T-168 二次修复（2026-11-24，待验收）

- 修复独立验收 P1：评测复用线上查询预处理与路由阶段，dry-run 在能力执行前停止；低置信度改写、常规提前改写与分解行为一致，优先规则仍看原文。改写模型复用网关解析与失败回退；评测语义版本 3，旧结果不能放行发布。
- 修复 P2：子能力只有收到自身归属账单才标记已计量，规划账单到账不再将未知子能力费用变成零；明确零价账单仍可显示零。
- 验证：Ruff、前端完整检查、真实 LiteLLM access-only E2E、111 项路由 / 改写 / 评测 / 追踪回归及最终评测 29 项通过；PostgreSQL 迁移升降级 / schema check 与全量 1891 项通过（1888 通过 / 3 跳过，3339.308 秒）。最终候选处理另由 29 项评测覆盖。无新增迁移或 API。
- 真实 Dify / JEV 效果及 Langfuse 路径 A 仍保留待验收；本轮确定性模型回归使用假引擎，未请求真实模型供应商。专用 E2E 资源已清理，不合入 main、不推送。

### T-168 两项修复复验（2026-11-24，通过）

- 对 `1fbc174` 独立验收：P1 改写后线上正常执行与评测决策一致，误通过的 L3 用例及发布门禁正确拦截；P2 子能力未知 / 零价 / 非零账单状态正确，规划点数不重复归属。
- 本轮评测 / 追踪 / 用量 70 项回归通过（69.702 秒），并用独立内存夹具复现原场景。未修改实现；整体任务的真实 Dify / JEV 和 Langfuse 路径 A 仍待验收，未合入 main。

### T-168 合入 main（2026-11-24）

- 按用户指令合入已复验修复，基于包含 T-181 的 `74eca8d`，无冲突；保留会话关联及审批回写改动。
- main 合并结果 Ruff 与评测 / 追踪 / 用量 / 意图运行时 / 工具审批 118 项回归通过（77.272 秒），前端与已验证分支一致。真实引擎遗留项仍待验收，仅本地合入，未推送。

### T-168 代码合入与后续验收拆分（2026-11-25）

- 用户决定先合入 `bda50ec` 的分类预算与重试代码，T-168 按代码范围关闭；默认总预算 15 秒、可重试失败最多一次，既有 L3 降级与发布门禁口径不变。
- 新增 T-182（待开发）：真实 JEV 复评、真实路径 A / Langfuse 验证、时限断言失败与负载复核。三项均未完成，T-168 的代码关闭不代表真实链路通过。
- main 合并无冲突，Ruff、分类器 / 意图运行时 / 评测 90 项（76.845 秒）及前端 TypeScript / lint / i18n / build 通过。先前全量中的时序失败仍由 T-182 复核，不宣称该项通过。不推送，不在本轮执行 T-182。

### T-124 Helm、私有化开关与白标自定义域名（2026-12-03，已完成：代码与本地验证完成，环境验收转 T-185）

- 新增 `deploy/helm/beework/`：API / Worker / Web Deployment、迁移与 bootstrap Job（pre-install / pre-upgrade Hook）、Service、Ingress（主域名 + 泛域名 + 自定义域名）、HPA、PDB、ServiceAccount、ConfigMap；密钥只引用 `secrets.existingSecret`，不写入 values。
- 私有化开关：`MULTI_TENANT_ENABLED`、`BILLING_ENABLED`、`MCP_STDIO_ENABLED`、`SINGLE_TENANT_*`、`INTERNAL_NETWORK_ALLOWLIST`、`CUSTOM_DOMAIN_TARGET`。单租户模式由迁移 Job 幂等创建固定 `enterprise` 租户、管理员、成员关系和无限配额订阅；平台租户 / 计费路由返回 404，`/auth/me` 下发前端隐藏开关。
- MCP stdio：连接模型新增 `command` / `args`，Worker 以无 shell 子进程运行并走 JSON-RPC；SaaS 默认关闭，关闭时 API 返回 `capability.stdio_disabled`。内网白名单同时作用于 URL 校验与工具 HTTP 请求。
- 白标自定义域名：每租户一条绑定、DNS 解析地址比对、`pending` / `active` 状态、Caddy on-demand TLS ask 端点；前端新增“设置 → 自定义域名”页面（加载 / 空 / 错误重试 / 保存中 / 无权限 / 删除确认）。
- 迁移 `0098_custom_domains`、`0099_mcp_stdio` 可升降级，`alembic check` 无差异。
- 验证：Ruff 通过；PostgreSQL 全量 2128 项通过（含新增部署、路由 404、单租户 bootstrap、自定义域名、stdio、内网白名单测试）；`helm lint` 与 `helm template` 通过；Caddyfile.prod 由 Caddy 2.8.4 `validate` 通过；前端 `tsc`、oxlint、build、i18n:check、test:renderer 通过。`style:check` 仍报 `App.css` 5 处既有 px 字号；未在本次改动范围。
- 未完成 / 阻塞：本机 Docker 凭据助手无法拉取基础镜像（keychain 不可访问），本轮 `compose.prod` 冒烟未重新执行；本机无 kind / k3d，Helm 安装冒烟未执行；真实集群、正式域名和真实证书未验收。Helm chart 已通过模板渲染，但集群验收需在有镜像仓库凭据的环境补做。
- 收尾（2026-12-04）：第 8 轮验收（026）通过，高危清零；任务状态为已完成（代码与本地验证完成，环境验收转新任务）。上一条所列环境验收项（kind / k3d `helm install` 冒烟、`Caddyfile.prod` 正式域名与真实证书、amd64 镜像、`check_prod_compose.sh` 干净环境复跑、单租户真实部署冒烟、真实 DNS 的 CNAME + TXT 全流程、Leo 浏览器人工验收）已转入 **T-185**（`docs/tasks/T-185-deployment-verification.md`），状态：待环境。这些项目未验证，不宣称通过。


### T-186 / WB-01 Workbench 客户端（2026-12-08，127 验收通过，已合入 main）

- `task/T-186-wb01` 已合入 main 的 0104/0105 与正式策略。在 Tauri/React 窗口接入设备域密码及 MFA 登录、mTLS 握手和授权范围展示。强制 SSO 仍依赖暂缓的 T-091。
- Rust 在旧授权失效后停止请求，等待在途任务退出后切停用态。断网后重新双认证。暂拒设备通道的任意命令，待 WB-04-A 提供可强制目录边界的执行沙箱。设备确认事务保留租户锁，旧客户端数据仍可提交首次 UI 回执。
- 证据：真实 Caddy mTLS、旧令牌策略 401、9 次默认轮询请求且停用后 5.25 秒未续发。在途文件任务终止，Rust 状态切换距吊销 0.953 秒。断网吊销后恢复的首个请求为握手，返回 401。Rust 29 项、真实 mTLS 集成 2 个场景、PostgreSQL 定向 163 项通过。首次全量 2355 项中 2352 通过，全量中的 3 个失败项已修正并在 6 项追加复验中通过。原生 GUI 启动被自动审批拒绝，实际绘制及停用回执链路、JA-04 和 P-01b 待签收。逐项验收见 [T-186 第 5 轮](./tasks/T-186-wb-client-activation.md#第-5-轮)。
- Leo 于 2026-12-07/08 裁定 WB-01 采用现有后端企业登录接口交付，无强制 SSO 验收场景，T-091 无需作为验收前置，F-01 通过。F-07 原生停用回执实测和最终快照全量重跑留待后续。裁定见 [T-186 第 6 轮](./tasks/T-186-wb-client-activation.md#第-6-轮)。
- 127 合并提交 `dd8271f`。独立 PostgreSQL 测试库迁移至 head，后端定向 149 项通过，Rust 29 项通过、1 项真实 mTLS 集成用例跳过，`cargo check --locked` 和 Workbench `npm run build` 通过。

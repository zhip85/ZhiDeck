# T-203 三层管理补全（PLAN BC-01）

**版本**：MVP 基线；V1 完善　**状态**：待开发

由派单 032 注册，038c 第 2 轮按[新版 PLAN](./PLAN-beework-workbench-portal-console.md)同步。PRD 口径以 PLAN 第一节为准。

## 依赖与外部条件

- 本仓前置：—。
- 外部条件：见子项。

## 目标、范围与验收

**BC-01 三层管理补全**（MVP 基线 / V1 完善），拆为五项交付物。本节「管理层级」指 PRD 第 3 条的 L1/L2/L3：
- **BC-01-A 设备许可与签发接口**（MVP，阻塞 WB-01）：设备许可额度、设备证书（mTLS）签发与吊销接口，控制台为唯一签发/吊销方。
  - AC-BC01A-1 签发后设备握手通过；超过许可额度 → 拒绝。
  - AC-BC01A-2 吊销后按 3.3 的 M3/M6 验证。
  - AC-BC01A-3 跨租户签发/吊销 → 404；无权限角色 → 403；签发与吊销均有审计。
- **BC-01-B 有效策略与吊销级联**（MVP，服务端）：3.3 的有效策略计算、服务端权限、吊销自上而下级联、policy_version。
  - AC-BC01B-1 管理层级 L1 设上限，管理层级 L2 在上限内放权，管理层级 L3 只能收窄；放宽被拒绝。
  - AC-BC01B-2 管理层级 L2 收回某授权后，下游员工的有效策略在 P-01a 内更新，policy_version 递增。
  - AC-BC01B-3 3.3 用例矩阵 M1、M2、M3、M6、M8 的服务端部分；离线授权快照签发与撤销纳入本交付物。
- **BC-01-C 管理层级 L1/L2 管理界面与审计隔离**（MVP 基线 / V1 完善）：管理层级 L1 的租户、全局模型目录、合规基线；管理层级 L2 的组织角色、门户配置、场景启用分发、Workbench 授权策略、企业配额与审计。Leo 于 2026-12-05 确认 MVP 范围为租户管理、设备许可界面、Workbench 授权策略界面、组织角色及分层隔离审计。全局模型目录、合规基线、门户配置、场景启用分发及企业配额列入 V1。
  - AC-BC01C-1 测试租户预置带标记串的业务内容（会话、任务、审计内容）；管理层级 L1 登录后遍历管理层级 L1 授权可访问的页面与 API 响应，标记串出现次数为 0。
  - AC-BC01C-2 管理层级 L2 管理员只能看到本租户；跨租户 → 404。
  - AC-BC01C-3 管理层级 L1 的审计只含元数据，不含业务内容。
- **BC-01-D 套餐与场景市场审核**（V1）：套餐、场景市场审核。
- **BC-01-E Workbench 版本发布**（独立按期签收）：MVP 交付首包版本登记及最低版本配置、提供版本拦截依据（WB-01、REL-01 前置）；V1 交付灰度范围设置（WB-08 前置）。
  - AC-BC01E-1（MVP）配置最低版本后，低于阈值进入升级页，等于阈值的有效设备可进入业务；留版本配置审计与两次握手记录。

适用 PLAN 第六节的分组说明、第八节页面映射及第九节验收总则。涉及写操作，逐接口记录成功、校验失败、无权与跨租户用例及留证。产品待确认问题按第十一节及 合作应用 PLAN 第九节关闭。

## 子交付物登记

依赖点名子编号时，以该子项完成为准。联合验收和发布项各自签收。

| 编号 | 交付物 | 期次 | 本仓前置 | 外部条件 | 状态 |
|---|---|---|---|---|---|
| T-203/BC-01-A | 设备许可与签发 | MVP | — | devices:view/manage 授权范围待产品确认 | 已关闭（服务端收口） |
| T-203/BC-01-B | 有效策略与吊销 | MVP | — | P-01a/b、P-02、P-03 及离线动作范围待产品确认 | 待开发 |
| T-203/BC-01-C | 管理界面与审计隔离 | MVP 基线；V1 完善 | — | Leo 2026-12-05 已确认 MVP 范围 | 待验收 |
| T-203/BC-01-D | 套餐与市场审核 | V1 | — | — | 待开发 |
| T-203/BC-01-E-MVP | 发布首包与最低版本配置 | MVP | — | — | 待开发 |
| T-203/BC-01-E-V1 | 灰度范围配置 | V1 | T-203/BC-01-E-MVP | — | 待开发 |
| T-203/JA-04 | 撤权与吊销联验 | MVP | T-186、T-189/WB-04-A、T-190、T-199、T-203/BC-01-A、T-203/BC-01-B | P-01a/b、P-02、P-03 及离线动作范围待产品确认 | 待开发 |

### JA-04 撤权与吊销联验

- **JA-04 撤权与吊销**（MVP）：跑 3.3 的 M1～M8 全矩阵。

## 不在范围

范围以 PLAN 对应期次和第一节 PRD 口径为界。TA-FE / TA-BE 由 合作应用 仓交付。

## 完成情况

> 以下内容只追加、不得覆盖或删除以往轮次。阶段结束时由执行该阶段的 Agent 按第 1、2、3……轮追加记录，并同步更新看板状态。

（尚无记录，状态：待开发。）

### 第 1 轮

- 阶段：038c 第 2 轮返修，任务规格同步
- 执行者：Codex（GPT-6）
- 日期：2026-12-04
- 结论：规格与看板已按新版 PLAN 同步，待文档复验；业务任务状态保持待开发。
- 记录：更新本页范围、依赖、分期和验收要求。仅文档，无迁移或接口实现，无真实第三方引擎实跑。

### 第 2 轮（T-203/BC-01-E-MVP 开发）

- 阶段：开发（子交付物 T-203/BC-01-E-MVP 发布首包与最低版本配置）
- 执行者：Claude（Agent）
- 日期：2026-12-04
- 结论：服务端交付与定向测试已完成，状态待验收。BC-01-E-V1 灰度范围配置不在本轮。
- 记录：
  - 新增：`models/workbench_release.py`（发布登记、最低版本策略、握手记录）、迁移 `0102_workbench_release`、`workbench_release.py`（版本解析与判定服务）、`schemas/workbench_release.py`、`api/workbench_release.py`；`models/__init__.py` 与 `api/__init__.py` 各注册一行。
  - 接口：平台管理员 `GET/POST /platform/workbench/releases`（登记版本，下载地址须 HTTPS 公网）、`GET/PUT /platform/workbench/min-version`（最低版本须为已登记版本，row_version 乐观锁）、`GET /platform/workbench/handshakes`；已登录租户成员 `POST /workbench/version-check`。
  - 规则：版本号仅接受 x.y.z 并按数值比较；低于最低版本返回 upgrade_required 及下载地址，等于或高于放行；未配置最低版本不拦截。每次检查写一条握手记录。登记版本与修改最低版本写平台审计，最低版本审计含新旧值。
  - 测试：`tests/test_workbench_release.py` 8 项通过（修复 ruff 后重跑仍为 8 项通过；ruff 0.14.0 `check .` 通过），覆盖 AC-BC01E-1（低于拦截、等于放行、两次握手记录）、校验失败、403、401、无 CSRF、乐观锁冲突、跨租户。迁移在 SQLite 上升级、降级、再升级通过，与模型比对无差异。
  - 未验证：未跑 PostgreSQL 全量套件和 `test-postgres.sh`（按任务要求，由批量验收统一跑）；未连真实第三方引擎。
  - 遗留：握手接口尚未绑定设备证书，BC-01-A 落地后由其握手调用 `evaluate_client_version`，`device_ref` 当前为客户端自报的不透明字段；WB-01 强制升级页与 REL-01 发布流程不在本单。

### 第 3 轮（T-203/BC-01-E-MVP 返修，对应 052 验收 F05、F06）

- 阶段：返修（052 批量验收 findings 逐条处理）
- 执行者：开发 Agent（本地 CLI 驱动）
- 日期：2026-12-05
- 结论：F05（BC-01-E 部分）、F06 已修复，定向测试与 ruff 通过；BC-01-E-MVP 状态改为待复验。
- 记录：
  - 分支做法：本分支 `git merge --no-ff` 并入 `task/T-187-sv02`（含 SV-01 与 SV-02 的返修提交），因此本分支含它们的代码与迁移；合入顺序必须是 SV-01 → SV-02 → BC-01-E。合并时 `docs/development-status.md` 冲突，保留双方内容。
  - **F06（已修复）**：迁移 `0100_workbench_release` 改名为 `0102_workbench_release`（`git mv`），down_revision 由 `0099_mcp_stdio` 改为 `0101_cross_end_session`；文档中的旧编号同步。PostgreSQL 上 `alembic upgrade head` 依次经过 `0099_mcp_stdio → 0100_device_tasks → 0101_cross_end_session → 0102_workbench_release`，`alembic heads` 为单头 `0102_workbench_release`，`alembic check` 无差异，降到 `0101_cross_end_session` 再升回成功。
  - **F05（已修复）**：`POST /api/v1/workbench/version-check` 是每个员工 Workbench 启动时都要调用的接口，依赖租户成员（并非控制台接口），按设计应对员工开放，因此在 `tests/test_employee_role.py` 的 `EMPLOYEE_PREFIXES` 登记 `/api/v1/workbench/`；平台管理员的发布、最低版本、握手记录接口在 `/api/v1/platform/workbench/` 下，不在登记范围，对员工仍关闭。该扫描用例此前对此路由在空请求体下得 422，登记后不再要求它返回 403。新增 `test_the_workbench_version_check_is_open_to_an_employee_and_validated`：员工可正常检查（200、allow），空体与非法版本号仍 422，跨租户 403 或 404，平台发布接口对员工不可达。接口代码本身未改。
  - 改动文件：`backend/migrations/versions/0102_workbench_release.py`（由 0100 改名）、`backend/tests/test_employee_role.py`、`docs/development-status.md`、本文件；其余为并入的 SV-01 / SV-02 提交。
  - 验证（一次性 PostgreSQL 17 容器 + Python 3.12 镜像，临时库，未碰主栈容器）：`ruff 0.14.0 check .` 通过；`test_workbench_release` 8、`test_employee_role` 14、`test_device_tasks` 24、`test_device_tasks_postgres` 4、`test_cross_end` 24 项通过。
  - 未连真实第三方引擎。遗留：AC-BC01E-1 联验缺口（握手尚未绑定设备证书，`device_ref` 为客户端自报字段）不计入本轮；`test_worker`、`test_portal_chat` 未在本分支重跑（分别已在 SV-01、SV-02 分支跑过）。

### BC-01-A 第 1 轮（开发）

- 阶段：BC-01-A 设备许可与签发，开发
- 执行者：AWS Quick（Balanced 模式）
- 日期：2026-12-05
- 结论：开发完成，状态改为待验收。其余子交付物（BC-01-B～E、JA-04）不在本轮范围，状态不变。
- 分支与基线：`task/T-203-bc01a`，代码基线为 main（755dfa8）。第一个提交 ab8b34e 是纯文档，取自 `task/T-186-208-plan-register` 的 PLAN、本任务文件和看板，不含该分支上的 CI 与测试改动。
- 记录：
  - **接口**（均在 `/api/v1` 下）：
    - 租户侧：`GET /devices/license`、`GET /devices`（`status`、`user_id` 筛选，分页）、`GET /devices/{id}`、`POST /devices`（签发，提交 CSR）、`POST /devices/{id}/revoke`、`POST /devices/handshake`（握手校验）。
    - 平台侧：`GET`、`PUT /platform/tenants/{tenant_id}/device-license`（设置额度，`row_version` 乐观锁，只有平台管理员可调）。
  - **设备许可额度**：每租户一行，没有记录视为 0 台。额度只统计未吊销且未过期的证书。下调额度不会吊销已有设备，但之后不能再签发。签发在 `lock_tenant` 下做额度检查，避免并发超发。
  - **证书签发**：每个租户有自己的设备 CA（ECDSA P-256），首次签发时创建，私钥经 `model_secrets` 按租户数据密钥加密存储。设备只提交 CSR，设备私钥不出设备，响应里没有任何私钥。证书主体由服务端决定，CSR 中的主体被忽略。扩展为 clientAuth、非 CA、SAN 带租户与设备标识，有效期 1～825 天。CSR 校验：PEM、签名有效、RSA 2048 位以上或 P-256 / P-384。
  - **吊销**：写入吊销时间、操作者和原因，同事务写审计。重复吊销 409。吊销后用该证书握手返回 401，并记录首次被拒的时间（`disabled_reported_at`），作为 AC-WB01-3 里"停用上报时间"的服务端依据。
  - **握手校验**：校验证书格式、是否登记、是否由本租户 CA 签发、是否在有效期内、是否已吊销、证书是否签发给当前登录用户。每次拒绝都写 `device.handshake_rejected` 审计（result=failure）。首次成功握手写 `device.activated`。
  - **权限**：`rbac.PERMISSION_CATALOG` 新增 `devices:view`、`devices:manage`，只授予 `tenant_admin`（5 个内置角色里只有它）。**待产品确认**：是否要给其他角色或自定义角色开放。握手接口只要求有效租户成员身份，不要求 `devices:*`，因为 Workbench 用户通常是门户员工。
  - **审计**：新增 `device.issued`、`device.revoked`、`device.activated`、`device.handshake_rejected`、`device_license.updated`。平台调整额度时同时写租户审计和平台审计（`tenant_id=None`）。`details` 只含标识、序列号、指纹，不含证书私钥或 PEM 正文。
  - **迁移**：`0103_devices`（原 `0100_devices`，已改接在 `0102_workbench_release` 之后），新增 `device_licenses`、`device_cas`、`device_certificates`，可降级。
  - **新增文件**：`models/devices.py`、`schemas/devices.py`、`device_service.py`、`api/devices.py`、`migrations/versions/0103_devices.py`、`tests/test_devices.py`。共享文件只各加一行注册：`rbac.py`、`models/__init__.py`、`api/__init__.py`。
  - **改动既有测试**：`tests/test_employee_role.py` 的员工可达前缀名单加入 `/api/v1/devices/handshake`。原因：该测试要求所有租户接口都拒绝员工，而握手要给员工用。设备管理类接口仍然拒绝员工，由 `test_device_management_without_permission_is_403` 覆盖。
  - **验证**：
    - `tests/test_devices.py` 共 12 项，全部通过。覆盖 AC-BC01A-1（签发后握手通过、超额度拒绝）、AC-BC01A-2 的服务端部分（吊销后旧证书握手 401）、AC-BC01A-3（跨租户 404、无权限 403、签发与吊销均有审计），另有校验失败（CSR 无效、RSA 1024、空名称、有效期越界、非本租户成员）、乐观锁 409、列表分页（`limit=101` → 422）、平台额度的 403 / 404 / 422。
    - 在一次性 PostgreSQL 17 上跑迁移：升级到 head、`alembic check`（无差异）、降级到 base、再升级到 head，均通过。
    - `ruff check .`（0.14.0）通过。
    - 受影响模块回归：`test_devices`（12 项）、`test_employee_role`、`test_portal_apps`、`test_conventions`、`test_portal_seats`、`test_tenant_auth`、`test_api_spec`、`test_entitlements`、`test_tenant_lifecycle`、`test_open_api`、`test_notifications`、`test_approvals`、`test_assistants`，在一次性 PostgreSQL 17 容器里共 **264 项通过，0 失败，0 错误**（160 秒），随后 ruff 再次通过。过程中 `test_employee_role` 先失败一次（握手接口被判为员工可达），按上面"改动既有测试"处理后通过。
  - **是否连过真实第三方引擎**：没有。本交付物不依赖 Dify、LiteLLM、Langfuse。证书由 `cryptography` 库在服务内签发，不接外部 CA。
  - **遗留与存疑**：
    1. `devices:view/manage` 的授权范围**待产品确认**，目前仅 `tenant_admin`。
    2. 吊销只在握手时生效。M3 里的"旧令牌调用任务 API 与配置拉取返回 401"、M6 里的 P-01a / P-01b 测量，依赖任务令牌和下发链路，属于 BC-01-B / WB-01，本轮未覆盖，也没有测量 P-01a / P-01b。
    3. 没有 CRL / OCSP，也没有证书续期或轮换接口。证书到期后需要重新签发。
    4. 握手目前是应用层校验：客户端把证书 PEM 交给接口。真正的 mTLS 终止（反向代理校验客户端证书并传给后端）需要部署侧配合，本轮没有做。
    5. 没有前端界面。设备许可的管理界面归 BC-01-C。
    6. 没有跑完整的 `./scripts/test-postgres.sh` 全量套件，也没有跑前端检查，因为本轮没有前端改动。全量由开发负责人验收时统一跑。
    7. 本轮没有 push，没有合入 main。


### BC-01-A 第 2 轮（返修，对应 055 复验 A01、A02、A05）

- 阶段：返修（055 复验 findings 逐条处理）
- 执行者：开发 Agent（本地 CLI 驱动）
- 日期：2026-12-05
- 结论：A01、A02、A05 代码与定向测试已完成，状态改为待复验；mTLS 的部署侧配置未在真实 Caddy 上验证（见遗留）。
- 记录：
  - 分支做法：本分支 `git merge --no-ff` 并入 `task/T-203-bc01e`（含 SV-01、SV-02、BC-01-E 的返修提交），提交 `9a7dd94`；因此本分支含它们的代码，合入顺序必须是 SV-01 → SV-02 → BC-01-E → BC-01-A → BC-02-A。冲突 5 处（api 注册、员工前缀、状态文档、PLAN、本文件），均保留双方内容；PLAN 取本分支一侧。
  - **A05（BC-01-A 部分，已修复）**：迁移 `0100_devices` 改名为 `0103_devices`，down_revision 改为 `0102_workbench_release`。本分支上 `alembic heads` 为单头 `0103_devices`。
  - **A01（已修复）**：握手不再接收请求体里的证书 PEM（`DeviceHandshakeRequest` 已删除）。设备身份只取自反向代理转发的、已通过双向 TLS 的客户端证书：请求头 `X-Device-Cert`（DER 的 base64）加 `X-Device-Proxy-Token`，令牌用常量时间比较，缺失或不符 401 `device.proxy_untrusted`，无证书 401 `device.client_cert_missing`，均留拒绝审计；未配置令牌（`DEVICE_PROXY_TOKEN` 为空）时握手整体 503 `device.mtls_not_configured`。服务端继续校验证书链属本租户 CA、有效期、吊销与证书属主。持有私钥的证明来自 TLS 握手本身（设备须对握手签名），Caddy 的设备域名配置 `client_auth mode require`，并剥掉外部请求自带的这两个头。生产环境设置令牌时要求至少 32 字符。
  - **A02（已修复）**：签发证书时同事务在任务通道登记同 id 的设备（`WorkbenchDevice`，无令牌）；握手成功才发放通道令牌（响应新增 `channel_token`，再次握手会使旧令牌失效）。吊销证书同事务调用 SV-01 的 `revoke_device`（令牌清除、排队任务取消、执行中任务转待复核）并撤销该设备的待确认与已批准确认；吊销审计记录关闭的任务数与撤销的确认数。吊销后旧令牌访问任务通道得 401（M3），且已吊销设备不再能取得通道令牌。
  - 新增回归：握手忽略请求体、代理令牌缺失或错误、未配置令牌 503；吊销后旧通道令牌 401、排队任务取消、确认撤销、审计；再次握手换令牌；已吊销设备拿不到令牌。既有握手用例改为走请求头。
  - 改动文件：`backend/src/beework/{config,device_service}.py`、`api/devices.py`、`schemas/devices.py`、`backend/tests/test_devices.py`、`backend/tests/test_employee_role.py`（合并）、`backend/migrations/versions/0103_devices.py`（由 0100 改名）、`config/caddy/Caddyfile.{local,prod}`、`compose.prod.yaml`、`.env.example`、本文件与 `docs/development-status.md`。
  - 验证（一次性容器 `bw-sv01-tools:latest`，Python 3.12，SQLite，未碰主栈容器）：`ruff 0.14.0 check .` 通过；`test_devices` 运行 34 项通过（返修前 29 项，新增 5 项）；`test_employee_role` 14、`test_device_tasks` 24、`test_workbench_release` 8、`test_cross_end` 24、`test_tenant_auth` 37 项通过。
  - 遗留：① Caddy 配置未在真实 Caddy 上启动验证，也未做真实客户端证书的端到端联调。② 握手接口要求登录会话，而设备域名与门户域名不同，浏览器会话 cookie 不会随设备域名请求发送；设备域名如何携带用户会话（同父域 cookie、或设备侧换取一次性票据）需要部署与 WB-01 对齐，本轮没有改。③ M6 的 P-01a / P-01b 计时没有测量：吊销与通道令牌失效是同一事务，没有计时用例；客户端停用页归 WB-01。④ 通道的撤权钩子对「角色收窄」仍未接线，归 BC-01-B。⑤ 未跑 PostgreSQL 迁移升降级，见回执中 A05 的链验证。


### BC-01-A 第 3 轮（返修，对应 059 复验 A01、A02）

- 阶段：返修（059 复验 findings 逐条处理，仅 A01、A02）
- 执行者：开发 Agent（本地 CLI 驱动，AWS Quick Balanced 模式）
- 日期：2026-12-05
- 结论：A01、A02 代码与定向测试已完成，状态改为待复验。真实 Caddy 与真实客户端证书的端到端联调仍未做（见遗留）。
- 记录：
  - **A01（已修复）**：设备域名原先只放行握手和任务通道，握手却依赖门户会话与 CSRF Cookie，而这两个 Cookie 只绑定门户主机。现在设备域有自己的登录身份入口：
    - 新增 `POST /api/v1/devices/login`（邮箱、密码、可选两步验证码、可选 `tenant_id`）。校验与门户登录一致：IP 限流与账号锁定、密码（未知邮箱同耗时）、强制 SSO、两步验证码（防重放）、受限账号。通过后只返回 2 分钟有效、绑定用户与租户的登录票据（JWT，`typ=device_login`，密钥由 `auth_secret` 派生）。不建立门户会话，不设置任何 Cookie。写 `device.login` 审计，失败写 `auth.login_failed` / `auth.mfa_failed`。
    - `POST /devices/handshake` 改为只认 `Authorization: Bearer <login_ticket>`，不再依赖 `get_tenant_membership` 与 `require_csrf`，也就不读门户会话和 CSRF Cookie。票据复用 `_resolve_tenant_membership`，因此成员状态、租户停用与只读、IP 白名单、白标域名仍然生效。设备由 mTLS 客户端证书（`X-Device-Cert` + `X-Device-Proxy-Token`）决定，这一段未改。
    - `config/caddy/Caddyfile.prod` 设备域放行路径加入 `/api/v1/devices/login`。
  - **A02（已修复）**：竞态原因是握手读到 `active` 后，吊销先提交，握手随后仍写回 `token_hash`。修法：
    - 握手先 `lock_tenant`，再对证书行和通道行加 `FOR UPDATE` 并 `populate_existing` 重读，之后才检查状态和写令牌。
    - 吊销接口先 `lock_tenant`，再对证书行 `FOR UPDATE` 重读，并在同一事务内吊销通道、清令牌、取消任务、撤销确认，持锁到提交。逻辑抽成 `device_service.revoke`。
    - 因此握手要么在吊销事务之前完成（令牌随即被吊销事务清除），要么在吊销提交之后开始并读到 `revoked`，必被拒。不存在吊销提交后仍写令牌的窗口。
  - **M3/M6 计时证据**：
    - `test_after_the_revocation_commit_the_handshake_is_refused_and_timed`（SQLite，全链路）：吊销提交后握手 401 `device.revoked`；旧令牌访问 `heartbeat` 与 `tasks/pending` 均 401（M3）；通道状态 `revoked` 且无令牌；记录 `revoked_at` 与首次被拒时间 `disabled_reported_at`，间隔 0.039 秒，断言 ≤ P-01a 的 5 秒。
    - `test_devices_postgres.py`（真实 PostgreSQL 17，两个用例）：
      1. 吊销事务未提交时启动握手，握手必须阻塞等待（1.5 秒后线程仍存活），提交后被拒，401 `device.revoked`，提交到拒绝耗时 0.015 秒，断言 ≤ 5 秒，且通道无令牌。
      2. 8 路并行（1 个吊销加 7 个握手），无论顺序，最终通道为 `revoked` 且无令牌，之后再握手 401。
  - 新增/改写测试：握手辅助函数改为「设备域登录 → 票据 → 握手」，全程不带门户 Cookie，并断言握手不设置任何 Cookie。新增：门户会话和 CSRF 不能当作握手身份（含把会话令牌当票据）、登录失败 / 限定租户 / 两步验证码缺失 / 票据过期 / 账号停用后票据失效。既有握手用例全部改走设备域登录。
  - 改动文件：`backend/src/beework/{device_service.py,api/devices.py,schemas/devices.py}`、`backend/tests/{test_devices.py,test_devices_postgres.py}`、`config/caddy/Caddyfile.prod`、本文件、`docs/development-status.md`。无迁移变更。
  - 验证（一次性 PostgreSQL 17 容器 + `bw-sv01-tools`，Python 3.12，未碰主栈容器）：`ruff 0.14.0 check .` 通过。`test_devices` 与 `test_devices_postgres` 共 39 项通过（`test_devices` 37 项，原 34 项，新增 3 项；PostgreSQL 并发 2 项）。受影响模块 `test_devices`、`test_devices_postgres`、`test_device_tasks`、`test_device_tasks_postgres`、`test_employee_role`、`test_cross_end`、`test_workbench_release`、`test_tenant_auth`、`test_api_spec`、`test_conventions` 共 184 项，183 通过，1 项错误，为不稳定的 WebSocket 用例（见遗留 ①）。
  - 是否连过真实第三方引擎：没有。
  - 遗留：
    1. `test_device_tasks.DeviceTaskTests.test_the_channel_syncs_acknowledges_and_deduplicates`（WebSocket，`CancelledError`）不稳定。单独运行在基线 `e6dd480` 上 6 次失败 4 次，本轮代码上 3 次失败 2 次，该用例走通道令牌，不经过握手或登录。整模块在本轮代码上 6 次失败 2 次，基线上 5 次失败 0 次，样本小，不能排除本轮改动的影响，需开发负责人复核。
    2. Caddy 配置未在真实 Caddy 上启动验证，也没有用真实客户端证书做端到端联调。登录路径放行只靠配置检查与测试。
    3. 登录票据 2 分钟内可重复使用，不是一次性。它只能打开握手，仍需客户端证书与代理令牌。需要一次性票据的话，要另加存储。
    4. M6 的 P-01b（客户端停用页）归 WB-01，本轮只覆盖服务端 P-01a。
    5. 设备域登录对启用 SSO 的账号返回 403，设备端暂不支持 SSO 登录。
    6. `api/devices.py` 引用了 `auth._resolve_tenant_membership`（私有函数），建议后续在 `auth.py` 暴露公开包装。
    7. 未跑完整 `./scripts/test-postgres.sh`、迁移升降级（本轮无迁移改动）与前端检查。

### BC-01-A 第 4 轮（返修，对应 064 复验 A02）

- 阶段：返修（064 复验 findings，仅 A02）
- 执行者：开发 Agent（本地 CLI 驱动，AWS Quick Balanced 模式）
- 日期：2026-12-05
- 结论：A02 在服务端范围内的证据缺口已补齐，状态改为待复验。客户端停用页与在途任务终止（P-01b）归 WB-01，本仓库没有客户端，仍未测量，见遗留。
- 记录：
  - **A02（服务端证据已补，P-01b 未覆盖）**：
    - M3 配置拉取 401：后端没有名为「配置」的独立设备接口。设备令牌可访问的路由只有 `heartbeat`、`tasks/pending`、`tasks/{id}/events` 和 WebSocket `/channel`。新增 `test_m3_every_device_route_refuses_the_old_token_after_the_revocation_commit`：吊销提交后，用旧令牌访问这四处全部返回 401 `device.unauthorized`（`tasks/pending` 带 `after_seq` 与 `limit` 参数再测一次），响应不含任务信息，`/channel` 在握手阶段即被拒绝。若 064 所称的「配置拉取」另有指向，请复验时指明，现有代码里没有对应路由。
    - M6 服务端停发计时与关联审计：通道此前被吊销关闭时不写审计。现在 `device_channel` 在授权结束关闭通道前调用新增的 `device_task_service.record_channel_closed`，写 `device_task.channel_closed` 审计，字段含 `device_id`、`cause`、`revoked_at`、`closed_at`、`stop_seconds`，同一次关闭只写一条，与 `device.revoked`、`device_task.device_revoked` 同属一次吊销。新增 `test_m6_an_open_channel_is_closed_and_audited_with_the_revocation_and_close_times`：通道在线时吊销，通道以 4401 关闭，断言审计里的吊销时间等于 `revoked_at`，`stop_seconds` ≤ 5 秒（P-01a），并核对 `device.revoked` 与 `device_task.device_revoked` 的设备与吊销时间一致；随后首次握手被拒，`disabled_reported_at` 与 `device.handshake_rejected` 审计均已记录。
    - 实测：SQLite 下吊销到通道关闭 0.011 至 0.015 秒，吊销到握手被拒 0.036 秒；PostgreSQL 下吊销提交到等待中的握手被拒 0.011 秒。
  - 改动文件：`backend/src/beework/device_task_service.py`、`backend/src/beework/api/device_channel.py`、`backend/tests/test_devices.py`、本文件、`docs/development-status.md`。无迁移变更，无新接口。
  - 验证（一次性容器 `bw-sv01-tools`，Python 3.12，连 `bw-sv01-pg` 里新建后已删除的临时库，未碰主栈容器）：`ruff 0.14.0 check .` 通过。`test_devices` 39 项通过（原 37 项，新增 2 项）。受影响模块 `test_devices`、`test_devices_postgres`、`test_device_tasks`、`test_device_tasks_postgres`、`test_employee_role`、`test_cross_end`、`test_workbench_release`、`test_tenant_auth`、`test_api_spec`、`test_conventions` 共 186 项全部通过，含 PostgreSQL 并发用例。
  - 是否连过真实第三方引擎：没有。
  - 遗留：
    1. P-01b（客户端进入停用页并终止在途任务）的计时与客户端侧关联审计没有补，因为客户端属于 WB-01，本仓库没有。服务端已提供两个可核对的信号：通道以 4401 关闭，且 `device_task.channel_closed` 审计带时间；重连后的首次握手返回 401 `device.revoked`。WB-01 需要在客户端侧上报停用时间并与上述审计关联，联验归 JA-04。
    2. 第 3 轮遗留 ①（`test_the_channel_syncs_acknowledges_and_deduplicates` 不稳定）本轮整批 186 项跑一次均通过，不代表已排除，仍需开发负责人复核。
    3. 第 3 轮遗留 ②、③、⑤、⑥、⑦ 未变。


### BC-01-A 第 5 轮（关闭：服务端收口）

- 阶段：关闭，按 Leo 的决定收口
- 执行者：开发 Agent（本地 CLI 驱动，AWS Quick Balanced 模式）
- 日期：2026-12-05
- 结论：BC-01-A 状态由待复验改为「已关闭（服务端收口）」。这是熔断后的关闭决定，不是验收通过。本轮只改文档，未改代码，未跑测试。
- 记录：
  - **决定**：Leo 于 2026-12-05 决定，BC-01-A 按服务端收口关闭，客户端侧的证据项转到 WB-01（T-186）。
  - **背景**：A02 连续两轮验收未过（064、067），触发熔断。
  - **依据**：
    1. 066 服务端已修。M3：吊销后旧令牌访问设备令牌可达的 4 处（`heartbeat`、`tasks/pending`、`tasks/{id}/events`、`/channel`）均被拒（401）。M6：通道以 4401 关闭并写 `device_task.channel_closed` 审计。`stop_seconds` ≤ 5 秒（P-01a）。细节见第 4 轮记录。
    2. 067 剩 A02-1、A02-2、A02-3 三项，均为客户端侧证据项，本仓库没有客户端，已转 WB-01。
  - **转出项**：A02-1 配置拉取 401 证据；A02-2 默认轮询停发计时；A02-3 客户端停用计时与关联审计；另有 P-01b 客户端侧。已登记到 `T-186-wb-client-activation.md` 的「转入待办」，只登记，未实现。
  - **未因关闭而消除的遗留**：第 3 轮遗留 ①（`test_the_channel_syncs_acknowledges_and_deduplicates` 不稳定，待开发负责人复核）、②（Caddy 与真实客户端证书未联调）、③（登录票据 2 分钟内可重复使用）、⑤（设备域登录不支持 SSO）、⑥（引用 `auth` 私有函数）、⑦（未跑完整 `test-postgres.sh`）。
  - **与 JA-04 的关系**：M6 的 P-01b 测量仍需 WB-01 补证，JA-04 的前置不变。

### 第 4 轮（T-203/BC-01-E-MVP 复验通过补记，合入 main）

- 阶段：复验通过补记（派单 055 / 059，2026-12-05）；合入 main
- 执行者：开发 Agent（本地 CLI 驱动，Claude Code）
- 日期：2026-12-06
- 结论：BC-01-E-MVP 复验通过（055 / 059，2026-12-05），已合入 main（合并提交 `c4df2de`）。
- 记录：
  - 本轮只补记验收结论，未改代码，未改迁移；复验结论原文以派单 055 / 059 为准，本仓库内未检索到原文。
  - 与 BC-01-A 的关系：BC-01-A 按服务端收口关闭（Leo 2026-12-05），不是验收通过，措辞见本文子交付物登记表与 BC-01-A 第 5 轮；本条补记不涉及 BC-01-A。


### BC-01-B 第 1 轮（服务端开发）

- 阶段：开发及本地检查
- 执行者：Codex（GPT-6）
- 日期：2026-12-06
- 结论：服务端改动已落到工作区。后端集成测试及本地 Web 服务验证受环境限制，状态为阻塞，AC-BC01B-1/2/3 仍待验收。
- 分支与基线：`task/T-203-bc01b-final` 已存在，初始 HEAD 和本地 main 同为 `ad516e2`，main 迁移图单头为 `0104_app_registry`。沿用该分支中可继续的未提交代码，不采用 r2 分支。未跟踪的 `workbench/` 不属于本轮。
- 完成记录：
  - 迁移 `0105_workbench_policy` 接 `0104_app_registry`，新增三个层级的策略、版本变更记录、离线快照与租户签名密钥表，包含 downgrade。
  - 新增 `models/workbench_policy.py`、`schemas/workbench_policy.py`、`api/workbench_policy.py` 和 `workbench_policy.py`。L1 设置上限，L2 授权，L3 收窄本人设备；未配置 L2 授权时默认关闭。写入使用 `row_version` 并以租户为单位在同一事务推进 `policy_version`。
  - 接口：`/api/v1/platform/workbench/policy-ceilings/{scope}`、`/api/v1/workbench/policy`、`/api/v1/workbench/policy/changes`、设备属主策略与自限接口、租户管理员快照撤销接口、`/api/v1/device/policy` 和 `/api/v1/device/offline-grants` 系列。
  - 修改成员、角色、证书、任务通道及跨端确认服务。关闭不合规的任务并撤销相应确认；撤回设备或成员身份时关闭通道，角色授权变动时使旧令牌失效。快照使用租户密钥签名，绑定租户、用户、设备、版本、动作范围和有效期；配置拉取同步最新策略与尚未过期的撤销记录，重复拉取仍可获取撤销。
  - 验证：改动 Python 文件编译检查、迁移图检查、8 条独立策略函数断言及 `git diff --check` 通过。新增 17 条定向用例和 1 条 PostgreSQL 并发用例，未能执行。系统 Python 3.9 导致定向及全量测试在导入期失败；Docker 套接字访问被拒，PostgreSQL 升降级、`alembic check`、Ruff、M6 计时证据未验证。前端源代码无改动，本机 TypeScript、Lint 和构建通过，Lint 与构建有警告。未连接第三方引擎。
  - 遗留：P-01a/b、P-02、P-03 与离线动作及确认级别需要产品确认。离线执行默认关闭。独立任务令牌的签发与传输契约、命令白名单的匹配口径待与 WB-04-A 对齐；本轮复用现有通道鉴权，服务端按动作类型和路径边界复核。客户端可信时间、验签、重连同步与停用证据由 WB-01/WB-04-A 及 JA-04 联验补齐。

## 问题

- 后端验证需要 Python 3.12 或可访问的 Docker。当前环境同时限制了本机服务监听，无法完成 5173 HTTP 200 检查。
- 产品待确认项按 PLAN 3.6 和第十一节保留，包含撤销时延、短期任务令牌 TTL、离线宽限及可离线执行的范围。
- 本地提交受阻。`.git/index.lock` 无写权限，提升权限请求未获批准。改动保留在目标分支工作区，未推送。


### BC-01-B 第 2 轮（收口落盘验证，派单 096a）

- 阶段：开发收口（审查未提交改动、迁移与全量测试实测、本地提交）
- 执行者：Claude Code（workbuddy/glm-5.4）
- 日期：2026-12-06
- 结论：第 1 轮遗留的服务端改动经实测可用，已本地提交到 `task/T-203-bc01b-final`（提交号见下），未推送。本轮只做验证与收口，**不是验收**，AC-BC01B-1/2/3 仍待验收；产品待确认项（P-01a/b、P-02、P-03、可离线动作范围）未变。
- 审查结论：第 1 轮改动连贯——迁移、模型、服务、接口、吊销级联接线与测试相互对应，无半截实现。沿用，未重做。
- 本轮修正（均为第 1 轮改动引入的问题，当时因测试入口不可用未被发现）：
  1. `alembic check` 在 0105 处报差异：`policy_ceilings.scope` 已是主键，迁移与模型又各声明一次唯一约束 `uq_policy_ceilings_scope`。迁移尚未提交，故在迁移和模型两侧一并删除该冗余约束。改动文件：`migrations/versions/0105_workbench_policy.py`、`models/workbench_policy.py`。
  2. `revoked_grants` 使用了不存在的 `OfflineGrant.revoked_at.is_not_none()`，设备拉取撤销列表（`GET /api/v1/device/offline-grants`）必然 500。改为 `is_not(None)`。改动文件：`workbench_policy.py`。
  3. 用例 `test_a_task_that_was_already_outside_the_policy_is_not_closed_twice` 断言任务状态为 `submitted`，但该设备离线，提交后状态为 `queued`，属用例预期写错。改为断言状态属于未下发的 `WAITING`。改动文件：`tests/test_workbench_policy.py`。
  4. Ruff 0.14.0 报 4 处导入排序（I001）与 1 处未使用导入（F401），已修正。
- 迁移验证（一次性 PostgreSQL 数据库 `beework_mig_check_0105`，未触碰开发库）：`alembic heads` 单头 `0105_workbench_policy`，`down_revision = 0104_app_registry`；`0104 → 0105` 升级、`0105 → 0104` 降级、再升级到头、降级到 base、再升级到头均通过；在 0105 处 `alembic check` 输出 `No new upgrade operations detected.`
- 验证命令与结果：
  - `./scripts/test-postgres.sh`（迁移升降级 + 后端全量，含 PostgreSQL 专用用例）：**Ran 2345 tests — OK**，0 失败、0 错误、0 跳过，耗时 695 秒。
  - Ruff 0.14.0 `check .`：`All checks passed!`（本机无 `uvx`，改用固定版本容器 `ghcr.io/astral-sh/ruff:0.14.0`）。
  - `tests.test_workbench_policy`：56 项通过；相邻模块 `test_devices`、`test_device_tasks`、`test_cross_end`、`test_custom_domains`、`test_employee_role`、`test_tenant_auth`：161 项通过。
  - 前端本轮无改动，未重跑 tsc / lint / build。
  - `curl 127.0.0.1:5173`：200（常驻栈全程未重启、未切换分支，检查前后状态一致）。
- 未做 / 遗留：
  - 未连接真实第三方引擎；未做真实设备、Caddy mTLS 与客户端侧联验（归 WB-01 / WB-04-A / JA-04）。
  - 浏览器页面验收未做（本单为服务端部分）。
  - 第 1 轮“问题”一节所列环境限制（Python 3.12、Docker、5173）在本轮执行环境中不存在，已不构成阻塞；该节按只追加规则保留原文，不作改写。

### BC-01-B 合入 main（派单 097a）

- 阶段：验收后合入（按 Leo 的自动合入规则，096b Copilot 验收通过、高危 0）
- 执行者：Claude Code（workbuddy/glm-5.4）
- 日期：2026-12-07
- 结论：`task/T-203-bc01b-final`（HEAD `66afd33`）已 `--no-ff` 合入 main，合并提交 `3384585`，并已推送 origin/main。看板 BC-01-B 行改为「已合入 main」。中危 3 项（B-01/B-02/B-03）与低危 5 项为后续事项，不挡合入。
- 合并过程：合并前 `git fetch origin` 核对，本地 main 领先 origin/main 3 个未推送 docs 提交（9ced803、438e872、2b78737），快进关系成立。合并冲突仅 1 处：`docs/development-status.md` 中 BC-01-B 小节（分支新增）与 main 侧 BC-01-A 返修标题改写（9ced803 改的）相邻，解法为两边保留——BC-01-B 小节置于前，标题更新为「096b Copilot 验收通过高危 0，097a 已合入 main」，BC-01-A 返修记录保留 main 侧措辞。工作区原有 7 个文件的他人 WIP 改动经 stash 暂存、合并后恢复，逐文件核对无丢失。
- 合并后验证（2026-12-07）：
  - `alembic heads`：单头 `0105_workbench_policy`（heads 与 current 一致）。
  - 定向回归（一次性 PostgreSQL 库 `beework_test_merge`，未触碰开发库）：`test_workbench_policy` 56 项、`test_device_tasks_postgres` 5 项、`test_devices_postgres` 2 项，全部 OK、0 失败。
  - Ruff 0.14.0 `check .`：`All checks passed!`（宿主机无 uvx，用 `local-artifacts/beework-bc01c-venv` 安装 ruff 0.14.0 执行）。
  - 前端 `npx tsc -b && npm run lint`：0 错误（12 条既有警告，非本次改动引入）。
  - `curl 127.0.0.1:5173`：200。
- 清理：本地分支 `task/T-203-bc01b-final` 已删除（该分支从未推送，无远端分支）。

### BC-01-C 完成记录（140b，2026-12-08）

- 在独立克隆的 `task/T-203-bc01c` 从 `c4edce5` 续跑。140 已提交租户管理接入、设备许可、Workbench 策略、分层审计与响应投影。企业组织和角色沿用既有「成员与权限」页面及其服务端规则。140b 的 `bad7516` 为原有隔离用例增加会话、设备任务和审计的租户侧阳性对照。无新迁移，无真实第三方引擎调用。
- 140 改动覆盖 `backend/src/beework/{api,schemas,auth.py,rbac.py}`、配套后端测试，以及 `frontend/src/pages/{platform,workbench,audit}`、导航和中英文字典。租户详情使用 `/platform/tenants/{tenant_id}/device-license` 与 `/platform/workbench/policy-ceilings/{scope}`，企业控制台使用 `/devices/license` 与 `/workbench/policy`。平台审计列表、CSV 和租户操作历史只返回元数据。
- 指定文件 `097b-bc01c-accept-codex.result` 在本机缺失，采用同派单的 `097b-rebase-bc01c-copilot.log` 中完整的验收清单与模块口径。新基线测试数有增加，下面列出实际运行结果。

| 097b 回归口径 | 097b | 140b |
|---|---:|---:|
| `test_workbench_policy` | 56 | 61 通过 |
| `test_tenant_auth` | 40 | 40 通过，阳性对照更新后单项复跑通过 |
| `test_devices`、`test_mail_settings`、`test_employee_role` | 66 | 71 通过 |
| 合计 | 162 | 172 通过、0 失败、0 跳过 |

M6 随上表实跑，两项服务端计时为 1.321 秒与 0.027 秒，均 ≤ 5 秒。相邻的 `test_custom_domains`、`test_workbench_release`、`test_mail` 和 `test_tenant_profiles` 共 105 项通过，另有 2 项 PostgreSQL 专用用例由全量套件覆盖。

| 097b 清单 | 140b 证据 |
|---|---|
| C-01 Workbench 策略界面与真实接口 | L1 策略上限、L2 企业策略实际保存并刷新读回，设备许可 L1 可编辑、L2 只读。默认拒绝、员工 403 与三层策略约束有回归。 |
| C-02 L1 页面与 API 证据 | 平台账号访问 45 条平台 GET，全部 200，参数化路径使用真实夹具，响应标记零命中。另核对 L1 访问带标记的租户资源为 403，以及同租户会话、任务、审计的阳性对照。Chrome 遍历 25 个 L1 页面或页签状态、扫描 153 条真实 API 响应，均为零命中。 |
| C-03 跨租户 404 | Workbench 策略读写、变更记录、离线授权撤销与成员、角色、组织、设备的读写均有跨租户 404 断言；存在与未知租户的响应一致。普通成员和白标域名越界有相应回归，原有域名限制仍适用于其余接口。 |
| C-04 任务失败诊断 | 平台任务响应和页面显示固定失败码与本地化说明。播种的失败原文、任务载荷、锁持有者和幂等键不出现在响应中，Chrome 可见「已用尽重试次数」。 |
| C-05 审计动作及操作者展示 | 平台审计和租户操作历史共用动作译名和操作者 ID 单元格；Chrome 验证两处「调整设备许可」及「操作者 ID」列头。未知历史动作保留代码回退，操作者仍按元数据 ID 展示，完整 ID 可查。 |

- AC-BC01C-1 对应 C-02。浏览器范围包括平台侧栏入口、个人资料、租户新建、租户详情、编辑及六个页签。邮件投递的错误只允许已知短码，历史未知值归为 `delivery_failed`。`PlatformOperationResponse.reason` 来自 L1 发起的租户生命周期申请，发起与复核均需平台授权。
- AC-BC01C-2 对应 C-03。L2 使用本租户成员身份进行查询，控制台角色创建、刷新读回和确认删除已在隔离租户实跑。AC-BC01C-3 的测试核对 L1 审计列表和租户操作历史固定六字段、CSV 与搜索不含标记，L2 的租户审计仍可打开业务明细。
- Chrome 复核 Workbench 两端的 1440／768／390 像素视口、原生 200% 网页缩放及中英文布局。核对许可输入范围及重新加载，策略确认弹窗的键盘焦点、Escape 和焦点返回，服务端 422 与输入保留。Ruff 0.14.0 通过，宿主机前端 tsc、lint、build、i18n 与 renderer 检查通过。`style:check` 仍报告 `App.css` 五处基线字号，和 `main` 的该文件逐字节一致。
- 原始回归与浏览器日志在本机 `local-artifacts/beework-140b-*.log`。异构验收、V1、双身份账号及真实设备吊销联验不计入本轮结果。

### BC-01-C 第 1 轮（140／140b 开发）

- 阶段：开发
- 执行者：Codex（GPT-6）
- 日期：2026-12-08
- 结论：MVP 实现、097b 定向回归与浏览器复核结束，进入自审。
- 记录：见 140b 完成记录。初始代码断点为 `c4edce5`，没有新增迁移。

### BC-01-C 第 2 轮（140b 自审）

- 阶段：Code Review（自审）
- 执行者：Codex（GPT-6）
- 日期：2026-12-08
- 结论：不通过，进入返修。
- Findings：
  - **140b-R01（中）** `backend/tests/test_security_hardening.py`。路由守卫清单只识别旧的租户成员依赖。使用 `get_isolated_tenant_membership` 的 13 个路径虽然执行成员归属检查，仍被清单误报为无租户守卫，导致全量测试失败。

### BC-01-C 第 3 轮（140b 返修）

- 阶段：返修
- 执行者：Codex（GPT-6）
- 日期：2026-12-08
- 结论：140b-R01 已修复，待复验。
- 记录：在 `backend/tests/test_security_hardening.py` 的 `TENANT_GUARDS` 中登记隔离鉴权依赖。实际接口权限逻辑保持一致。路由清单、浏览器安全头和跨租户定向复跑共 5 项通过，Ruff 通过。

### BC-01-C 第 4 轮（140b 返修复验）

- 阶段：返修复验
- 执行者：Codex（GPT-6）
- 日期：2026-12-08
- 结论：通过，转待验收。
- 记录：`git fetch origin` 后按任务分支 `cbea855` 复查。140b-R01 已修复，安全清单及相关复验 5 项通过。临时无守卫资源路径仍被清单拒绝。返修只改测试对守卫依赖的登记，复验未发现新增问题。

#### 全量补验与环境记录

- 隔离 Compose 项目 `beework140` 启动成功。`./scripts/test-postgres.sh` 在 PostgreSQL 上完成升级至 `0105_workbench_policy`、`alembic check`（无差异）、降级至 `base`、再次升级。此交付物无新增迁移。
- **未验（沙箱限制）** `./scripts/test-postgres.sh` 的容器内顺序全量。测试子进程被杀死，退出码 137；迁移检查已完整结束。随后宿主机按同一标准发现清单运行 114 个模块、2,375 项，PostgreSQL 专用测试仍使用隔离数据库。首次全量 2,374 项通过、1 项失败、0 跳过；唯一失败是 140b-R01，修复后单项及关联用例复验通过。合并全量与返修结果，2,375 项均有通过证据。分组日志为 `local-artifacts/beework-140b-shard-*.log`，复验日志为 `local-artifacts/beework-140b-reverify.log`。
- 设备及跨端任务 PostgreSQL 定向回归 8 项通过，包含真实数据库锁和并发签发，M6 在提交吊销后 0.036 秒拒绝握手。租户资料的两项 PostgreSQL 专用用例已另外实跑通过，补齐定向套件中的两个跳过项。
- 容器内 `npx tsc -b && npm run lint && npm run build` 在限制编译资源后完整通过，lint 有 10 条警告、0 错误。`style:check` 的五处基线字号仍待另行处理。隔离控制台 HTTP 200，Ruff 复跑通过。
- **未验（沙箱限制）** 真实桌面设备、Caddy mTLS 和在线停用回执的联合验收依赖实际设备环境，由 JA-04 等交付物跟进。第三方引擎未联验。本轮没有变更模型或网关，`check_gateway_e2e.py` 不适用。

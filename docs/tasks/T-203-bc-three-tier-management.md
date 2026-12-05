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
- **BC-01-C 管理层级 L1/L2 管理界面与审计隔离**（MVP 基线 / V1 完善）：管理层级 L1 的租户、全局模型目录、合规基线；管理层级 L2 的组织角色、门户配置、场景启用分发、Workbench 授权策略、企业配额与审计。MVP 基线范围拟定为：租户、设备许可、Workbench 授权策略、组织角色、审计按层隔离；其余 V1（待确认，见第十一节）。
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
| T-203/BC-01-A | 设备许可与签发 | MVP | — | — | 待开发 |
| T-203/BC-01-B | 有效策略与吊销 | MVP | — | P-01a/b、P-02、P-03 及离线动作范围待产品确认 | 待开发 |
| T-203/BC-01-C | 管理界面与审计隔离 | MVP 基线；V1 完善 | — | MVP 拆分范围待产品确认 | 待开发 |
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

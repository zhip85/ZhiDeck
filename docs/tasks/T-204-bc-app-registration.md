# T-204 应用注册框架（PLAN BC-02）

**版本**：MVP　**状态**：待开发

由派单 032 注册，038c 第 2 轮按[新版 PLAN](./PLAN-beework-workbench-portal-console.md)同步。PRD 口径以 PLAN 第一节为准。

## 依赖与外部条件

- 本仓前置：—。
- 外部条件：见子项。

## 目标、范围与验收

**BC-02 应用注册框架**（MVP，合作应用 接入前置），拆为三项交付物：
- **BC-02-A 应用条目与凭证**（MVP，阻塞 TA-BE-04）：应用条目 CRUD、应用凭证签发/轮换/吊销，凭证绑定（应用、租户、渠道）。
- **BC-02-B 命名空间、计量审计账户、数据边界声明**（MVP）：场景包命名空间、计量审计账户、数据边界声明（字段按 3.5）；提供应用凭证 Runtime 调用并消费 ToA 回调入口，按 `call_id` 计量对账。
- **BC-02-C 控制台模块挂载与租户可见性**（MVP）：应用的管理模块挂载到控制台、哪些租户可见、控制台操作者权限点、下线时解绑。
- AC-BC02-1 用一个示例应用完整走通：注册 → 调用 Runtime → 计量出账 → 下线。
- AC-BC02-2 模块挂载：注册后，已启用租户的授权操作者在控制台看到该应用模块；未启用租户、无权限点的用户看不到，直接访问其路由与 API → 403/404。
- AC-BC02-3 下线：凭证失效、命名空间冻结、模块卸载、计量账户封存；下线后再用旧凭证调用 → 拒绝。
- AC-BC02-4 3.5 的两租户越权、敏感字段扫描、凭证轮换与吊销用例。

适用 PLAN 第六节的分组说明、第八节页面映射及第九节验收总则。涉及写操作，逐接口记录成功、校验失败、无权与跨租户用例及留证。产品待确认问题按第十一节及 合作应用 PLAN 第九节关闭。

## 子交付物登记

依赖点名子编号时，以该子项完成为准。联合验收和发布项各自签收。

| 编号 | 交付物 | 期次 | 本仓前置 | 外部条件 | 状态 |
|---|---|---|---|---|---|
| T-204/BC-02-A | 应用条目与凭证 | MVP | — | — | 已完成（055/059） |
| T-204/BC-02-B | 命名空间、计量、审计与数据边界 | MVP | T-204/BC-02-A | — | 待开发 |
| T-204/BC-02-C | 控制台模块挂载与 ToA 机构绑定 | MVP | T-204/BC-02-A | — | 待验收 |
| T-204/REL-02 | 控制台注册侧上线 | MVP | T-204/BC-02-A、T-204/BC-02-B、T-204/BC-02-C | 发布与回退负责人待产品确认 | 待开发 |
| T-204/JA-05 | BeeWork × 合作应用 接入联验 | MVP | T-204/REL-02、T-208/BC-06-D（仅 AC-BC06-4 操作 ID 查询验收通过，不含 B9-3 导出审批 AC-BC06-5）；用例 4 另需 T-205 的账号停用 | TA-BE-04-A/S、TA-BE-11、TA-BE-06-A；REL-05 先签收；T-207 的试点场景/话术/提醒切片按用例取证 | 待开发 |
| T-204/REL-03 | 两仓上线顺序 | MVP | T-204/REL-02、T-204/JA-05 | TA-BE-04-A/S、REL-05、REL-04；发布与回退负责人待产品确认 | 待开发 |

M1 接入以 [ToA M1 两仓接口与联合验收基线 v1](https://github.com/zhip85/ToA-Agent-Assistant/blob/dae75cc775b797e698de04943b06665b599a455f/docs/tasks/m1-cross-repo-contract.md) 为准。注册侧现有 `POST /api/v1/app-calls/verify` 只做三元组校验；BC-02-B 的 `POST /api/v1/app-calls/scenes`、向 ToA 回调、Runtime 计量和试点 REL-02 仍待实现或签收。应用凭证采用三元组绑定头；旧凭证在轮换后立即拒绝。联验用两个租户、两个应用验证绑定失败、轮换和吊销，扫描数据库、审计、日志和 Langfuse 的敏感标记应为零。

BC-02-B 接收顶层必填的 `step_id`，其值取自版本化场景包的步骤定义，符合 `^[a-z][a-z0-9_]{0,63}$`。按 `(app_id, tenant_id, channel_id, correlation_id, scene_package_id, scene_version, step_id)` 原子登记并分配 `call_id`。同键异参返回 409。同键同参处于受理或执行中时立即返回 202 和原 `call_id`，终态返回 200 和原回执。重送只回执，每个 `call_id` 结算一次。ZhiDeck 发出终态回调，ToA 接收并按原调用对账。

### REL-02 控制台注册侧上线

- **REL-02 控制台/注册侧上线**（MVP）：BC-02 的应用注册、模块挂载与 合作应用 应用条目启用，试点租户可见性设置。回退：下线应用条目，凭证吊销。

### JA-05 BeeWork × 合作应用 接入联验

- **运行前置**：REL-05（合作应用 PLAN 二之三登记的试点场景启用验证）已单独签收后，才运行 JA-05；JA-05 不包含启用验证本身，也不替代 REL-05 签收。小程序侧的动作可用开发者工具或体验版执行，不要求 REL-04 的提审与上线。
- **用例 1 接入链路**（MVP，跨仓）：BC-02 注册 → TA-BE-04 的续保场景调用 → BeeWork 审计与追踪（仅脱敏内容）→ 计量对账 → 控制台模块可见，一个 correlation_id 能串起 partner-app-service 日志、BeeWork 审计、追踪。
- **用例 2 M1 跟进回填**（对应 合作应用 PLAN 里程碑 M1）：小程序跟进回填动作 → partner-app-service 生成操作 ID 并透传为 correlation_id 调用 Runtime → 回填落库 → 待办与客户时间线即时一致 → 在控制台按该操作 ID 查询，整次回填涉及的小程序动作、Runtime 调用、业务落库与待办更新出现在同一结果里。
- **用例 2 的控制台查询入口**（046-04）：接口 = 控制台「按操作 ID 查询」接口（BeeWork 侧按 correlation_id 取审计与追踪；合作应用 侧的业务落库与待办更新经 TA-BE-06-A 的操作记录查询接口取回，该接口由 合作应用 补丁 046-04 联动登记）；页面 = 合作应用 应用模块的「操作审计」页（v6 B9-1），支持按操作 ID 检索；工单 = T-208/BC-06-D（MVP）。接口由 T-208 提供 `GET /api/v1/app-management/toa/operations/{operation_id}`，调用 ToA `GET /v1/ops/{org_id}/operations/{operation_id}`。路径和 v1 字段见 [ToA M1 两仓接口与联合验收基线 v1](https://github.com/zhip85/ToA-Agent-Assistant/blob/dae75cc775b797e698de04943b06665b599a455f/docs/tasks/m1-cross-repo-contract.md)。
- **前置范围**（053-01）：JA-05 登记的 BC-06-D 依赖，只取其中「按操作 ID 查询」部分，以 T-208 的 AC-BC06-4 验收通过为准；这是对本文「依赖点名子编号时，以该子项完成为准」通则的明示例外。BC-06-D 内 B9-3 数据导出审批（AC-BC06-5）的审批对象与审批人待产品确认，不阻塞 JA-05 与 M1 联验，也不得用来替代 AC-BC06-4。
- **用例 3 违规草稿拦截**：话术类场景产出违规草稿，被 TA-BE-04 的审核拦截点拦下、不出服务；用同一操作 ID 在控制台能查到拦截记录，查询结果中没有已发出的违规内容。
- **用例 4 代理人停用**（046-02；规则以 合作应用 PLAN TA-BE-01 的统一停用规则为准）：控制台停用一名代理人（T-205 AC-BC03-3）后：① 停用前签发的旧令牌调用任何业务接口都失效；② 该代理人的业务调用与助理场景调用被拒；③ 经身份校验后，本人历史记录可读、个人数据可导出；④ 停用、历史读取与导出均有审计，且可按操作 ID 查询。「拒绝小程序登录」不再作为通过条件。先后：T-205 本仓部分先签收，用例 4 在其完成后执行，结论回填 T-205/AC-BC03-3 的联调栏。

### REL-03 两仓上线顺序

- **REL-03 两仓上线顺序**（MVP）：① REL-02 已签收（BeeWork 候选：BC-02 + 模块挂载 + 续保场景包启用机制）；② partner-app-service 部署并接入（TA-BE-04-A）；③ **REL-05 试点场景启用验证**单独签收（TA-BE-04-S 在试点租户启用、可见、可调用；不含 JA-05）；④ 运行 **JA-05** 联验；⑤ **REL-04 小程序首发提审与发布**（体验版先行；提审与上线以 JA-05 通过为前置；驳回重提与回退处置见 合作应用 补丁 046-07）；⑥ 试点放量。回退顺序相反。
- **互引与先后**：REL-05 → JA-05 → REL-04（提审、上线）→ REL-03 步骤⑥；REL-05 不依赖 JA-05，无环。REL-04、REL-05 的定义在 合作应用 PLAN 二之三「子交付物登记」，独立签收条款已写入 ToA PLAN。发布与回退责任人、无上一已审核版本时处置及试点续保包入口和所有者待产品确认。
- 待产品确认：发布与回退负责人；试点续保包入口与所有者；无上一已审核版本时的回退处置。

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

### 第 2 轮

- 阶段：046 复审返修（文档）
- 执行者：AWS Quick（Balanced 模式，经本地 CLI）
- 日期：2026-12-04
- 结论：046-02、046-04、046-07 的 BeeWork 侧已改，待 046 复验；业务任务状态保持待开发。
- 记录：JA-05 拆为四个用例（接入链路、M1 回填及控制台按操作 ID 查询入口、违规草稿拦截、按 TA-BE-01 统一规则的停用），点名接口、页面与工单（T-208/BC-06-D）；REL-03 改为 REL-05 → JA-05 → REL-04 → 放量，更正不存在的「合作应用 PLAN 第七节」引用，补 REL-04/05 互引。仅文档，无迁移或接口实现，无真实第三方引擎实跑。遗留：发布与回退负责人、试点续保包入口与所有者、无上一已审核版本时的回退处置待产品确认；REL-04/05 正文待 合作应用 补丁 046-07 落库。

### 第 3 轮

- 阶段：056 复验返修（文档；合作应用 合并基线返修第二轮）
- 执行者：AWS Quick（Balanced 模式，经本地 CLI）
- 日期：2026-12-05
- 结论：053-01 的 BeeWork 侧已改，待复验；业务任务状态保持待开发。
- 记录：JA-05 对 T-208/BC-06-D 的前置收窄为 AC-BC06-4（按操作 ID 查询）验收通过，B9-3 导出审批（AC-BC06-5）不进前置，并写明这是对子编号依赖通则的例外；同步 T-208、看板、PLAN。仅文档，无迁移或接口实现，无真实第三方引擎实跑。遗留：B9-3 审批对象与审批人待产品确认；REL-04/05 正文仍待 合作应用 补丁 046-07 落库。

### BC-02-A 第 1 轮（开发）

- 阶段：BC-02-A 应用条目与凭证，开发
- 执行者：AWS Quick（Balanced 模式，经本地 CLI）
- 日期：2026-12-05
- 结论：开发完成，状态改为待验收。BC-02-B、BC-02-C、REL-02、JA-05、REL-03 不在本轮，状态不变。
- 分支与基线：`task/T-204-bc02a`，代码基线为 main（755dfa8）。第一个提交 a191fe6 是纯文档（基线文档），取自 `task/T-186-208-plan-register` 的 PLAN、本任务文件和看板，不含该分支上的 CI 与测试改动。
- 记录：
  - **范围**：只做平台侧（管理层级 L1）。租户侧权限点、模块挂载、租户可见性属于 BC-02-C，本轮没有新增 rbac 权限，也没有前端。命名空间、计量审计账户、数据边界声明属于 BC-02-B，未做。
  - **接口**（`/api/v1` 下，均需平台管理员；写操作需 CSRF）：`GET`、`POST /platform/apps`；`GET`、`PUT /platform/apps/{id}`（`row_version` 乐观锁）；`POST /platform/apps/{id}/offline`；`GET`、`POST /platform/apps/{id}/credentials`（签发）；`POST .../credentials/{cid}/rotate`；`POST .../credentials/{cid}/revoke`。调用校验：`POST /app-calls/verify`，只用应用凭证认证，不走会话。
  - **应用条目**：`app_key`（小写短标识，唯一）、名称（不区分大小写唯一）、描述、状态 active / offline。不删除，只下线。下线后不可再编辑、不可再签发。
  - **凭证**：`bwa_` 加 32 位随机字符，只存 SHA-256 哈希和掩码，明文仅在签发或轮换响应里出现一次。绑定（应用、租户、渠道），同一绑定同时只允许一个未吊销且未被轮换替代的凭证（部分唯一索引，另有应用层检查）。可选有效期。签发在 `lock_tenant` 下进行，租户必须处于可服务状态。
  - **轮换**：签发同绑定的新凭证并关联 `rotated_from_id`。`grace_minutes=0` 时旧凭证立即吊销；大于 0 时旧凭证在宽限期内继续有效，到期失效，被替代的凭证不能再次轮换。
  - **吊销与下线**：吊销记录时间、操作者和原因，重复吊销 409。应用下线时把该应用所有未吊销凭证一并吊销（原因 `app_offline`），对应 AC-BC02-3 的凭证部分；命名空间冻结、模块卸载、计量账户封存属 BC-02-B / C。
  - **逐调用绑定校验（PLAN 3.5）**：请求头 `X-App-ID`、`X-App-Tenant-ID`、`X-App-Channel-ID` 必须齐全且与凭证绑定一致，否则 403 `app_credential.binding_mismatch`。凭证无效、已吊销 → 401，已过期 → 401，应用已下线 → 403，租户不可用 → 403。能定位到凭证的拒绝写租户审计（result=failure），未知令牌无租户可记。接口路径、请求头名称和凭证格式是本轮自行定的，合作应用 接入前需与 TA-BE-04 对齐。
  - **审计**：`app.created/updated/offline`（平台审计）、`app_credential.issued/rotated/revoked`（租户审计加平台审计各一条）、`app_credential.rejected`。`details` 不含明文凭证和哈希，测试断言覆盖。
  - **迁移**：`0101_app_registry`，新增 `registered_apps`、`app_credentials`，可降级。**编号说明**：`task/T-203-bc01a` 已占用 0100（`0100_devices`，上游同为 `0099_mcp_stdio`）。本分支以 main 为基线，故跳过 0100、直接用 0101 避免重名；两个分支都合入后会出现两个迁移 head，合入者需要补一个合并迁移。
  - **新增文件**：`models/app_registry.py`、`schemas/app_registry.py`、`app_service.py`、`api/app_registry.py`、`migrations/versions/0101_app_registry.py`、`tests/test_app_registry.py`。共享文件只各加一行注册：`models/__init__.py`、`api/__init__.py`。
  - **验证**（均在一次性容器内完成，没有触碰主栈容器）：
    - `tests/test_app_registry.py` 共 36 项通过：新增 19 项，另有 17 项是继承 `AssistantTests` 夹具的基类用例。覆盖成功并写审计、校验失败（key 格式、空名称、超长、重名重 key、有效期越界）、无平台管理员 403、未知应用 / 凭证 / 租户 404、跨应用访问凭证 404、过期 `row_version` 409、分页（`limit=101` → 422）、应用 / 租户 / 渠道不一致的越权用例、凭证过期、轮换（含宽限期）、吊销、应用下线级联、敏感值扫描（明文和哈希不出现在响应与审计里）。
    - 受影响的 14 个模块（`test_app_registry`、`test_employee_role`、`test_security_hardening`、`test_entitlements`、`test_tenant_profiles`、`test_prompt_suggestions`、`test_portal_seat_check`、`test_portal_resources_postgres`、`test_portal_agent_postgres`、`test_retire_flow_canvas_migration`、`test_conventions`、`test_tenant_auth`、`test_usage`、`test_webhooks`）在一次性 PostgreSQL 17 上共 **232 项通过，0 失败，0 错误**（约 72 秒）。
    - 迁移在一次性 PostgreSQL 17 上升级到 head、`alembic check`（无新增操作）、降级到 base、再升级到 head，均通过。
    - `ruff check .`（0.14.0）通过。
  - **是否连过真实第三方引擎**：没有。本交付物不依赖 Dify、LiteLLM、Langfuse。
  - **遗留与存疑**：
    1. 按 BC-02-C 的权限点定义租户侧可见与操作者权限；本轮的应用与凭证接口只有平台管理员能访问。
    2. 校验接口只负责「凭证加三项 ID 是否一致」，还没有被 Runtime 调用链接入（AC-BC02-1 的调用 Runtime、计量出账属 BC-02-B 与 TA-BE-04 联调）。
    3. 凭证格式、请求头名称、校验接口路径待与 合作应用 仓（TA-BE-04）确认；渠道 ID 目前是应用自定义的字符串，没有渠道注册表。
    4. 迁移编号与 T-203 的 0100 并行，合入后需补合并迁移（见上）。
    5. 单独运行 `test_webhooks` 会因 `test_channels` 触发循环导入而失败，在 main 上同样出现，与本任务无关；和其他模块一起加载时通过。
    6. 没有跑完整 `./scripts/test-postgres.sh` 全量套件，也没有跑前端检查（本轮无前端改动），由验收时统一执行。
    7. 本轮没有 push，没有合入 main。


### BC-02-A 第 2 轮（返修，对应 055 复验 A03、A04、A05）

- 阶段：返修（055 复验 findings 逐条处理）
- 执行者：开发 Agent（本地 CLI 驱动）
- 日期：2026-12-05
- 结论：A03、A04、A05 已修复，定向测试、ruff 与 PostgreSQL 迁移升降级通过；状态改为待复验。
- 记录：
  - 分支做法：本分支 `git merge --no-ff` 并入 `task/T-203-bc01a`（含 SV-01、SV-02、BC-01-E、BC-01-A 的返修提交），提交 `cffcfb7`；合入顺序必须是 SV-01 → SV-02 → BC-01-E → BC-01-A → BC-02-A。冲突仅两处文档（看板、状态文档），BC-01-A 行取待验收，BC-02-A 行保留待验收。
  - **A05（已修复）**：迁移 `0101_app_registry` 改名为 `0104_app_registry`，down_revision 改为 `0103_devices`。本分支 `alembic heads` 为单头 `0104_app_registry`。
  - **A03（已修复）**：按 PLAN 3.5，轮换后旧凭证立即被拒，去掉宽限期。轮换一律在同事务内吊销旧凭证（`revoke_reason=rotated`），新凭证沿用同一绑定。`CredentialRotateRequest` 禁止多余字段，带 `grace_minutes` 的请求得 422，不会被静默忽略；审计不再记录 `grace_minutes`。原“宽限期内旧凭证返回 200”的用例改为：旧凭证 401、新凭证 200、再次轮换得 409 `app_credential.revoked`、绑定仍然唯一。
  - **A04（已修复）**：在数据库层加大小写不敏感的唯一索引 `uq_registered_apps_name_lower`（`lower(name)`，迁移与模型同步）。创建与改名在写入时捕获 `IntegrityError` 并返回 409，创建时重查区分标识冲突与名称冲突，改名返回 `app.name_taken`；回滚后没有重复记录，也没有多余审计。
  - 新增回归 4 条（均在未修复代码上失败）：轮换无宽限期；数据库拒绝大小写不同的重名；并发创建同名得 409；并发改名为已用名称得 409，原名称与 row_version 不变。并发由测试在预检之后让另一写入者先提交来确定性复现。
  - 改动文件：`backend/migrations/versions/0104_app_registry.py`（由 0101 改名并加索引）、`backend/src/beework/api/app_registry.py`、`models/app_registry.py`、`schemas/app_registry.py`、`backend/tests/test_app_registry.py`、`docs/tasks/README.md`、`docs/development-status.md`、本文件。
  - 验证：一次性容器 `bw-sv01-tools:latest`（Python 3.12，SQLite）：`ruff 0.14.0 check .` 通过；`test_app_registry` 39 项通过（返修前 36 项，新增 4 项、删除 1 项旧宽限用例）。一次性 PostgreSQL 17 容器（已清理）：`alembic upgrade head`、`alembic check`（无差异）、降到 base、再升到 head 通过；在 PostgreSQL 上直接插入大小写不同的重名被唯一索引拒绝。未碰主栈容器。
  - 遗留：完整 Runtime 调用、计量、模块卸载（AC-BC02-3、AC-BC02-4 的其余部分）仍待对应交付物联验；本轮未做 PostgreSQL 真并发（两条连接同时写）用例，并发只由唯一索引的数据库语义加测试内的确定性复现覆盖。

> 合并说明（2026-12-06，合入 main）：本文件由 main 与 `task/T-204-bc02a` 两版合并而成。子交付物登记表中 BC-02-A 行取 bc02a 侧状态（待验收，负责人 AWS Quick（Balanced）），JA-05 行与「前置范围」段保留 main 的 056 返修版本（3d00eed；bc02a 侧为未返修的 PLAN 注册基线）；完成情况两边全部保留，按时间顺序排列（第 1～3 轮在前，BC-02-A 第 1、2 轮在后）。

### BC-02-A 第 3 轮（复验通过补记，合入 main）

- 阶段：复验通过补记（派单 055 / 059，2026-12-05）；合入 main
- 执行者：开发 Agent（本地 CLI 驱动，Claude Code）
- 日期：2026-12-06
- 结论：BC-02-A 复验通过（055 / 059，2026-12-05），已合入 main（合并提交 `d5d30c8`）。
- 记录：
  - 本轮只补记验收结论，未改代码，未改迁移；复验结论原文以派单 055 / 059 为准，本仓库内未检索到原文。
  - 迁移 `0104_app_registry` 接在 `0103_devices` 之后，合入后 `alembic heads` 为单头 `0104_app_registry`。

### BC-02-C 第 1 轮（开发）

- **阶段** 开发，关闭派单 125 记录的挂载和机构映射阻塞项。
- **执行者** Codex（GPT-6）
- **日期** 2026-12-12
- **结论** 控制台挂载、租户授权和 08-D 服务端接线已实现，状态为待验收。
- **记录** 任务分支 `task/T-204-bc02c` 基于 `origin/main@8442745`，与派单 125 使用同一基线。

#### BC-02-C 完成记录

- **启用和下线** 使用 BC-02-A 的平台应用注册 API 注册 `app_key=toa`。管理层级 L1 在「平台 → 租户详情 → 应用管理」为指定租户启用。停用租户的 ToA 模块时清除该绑定。应用条目下线时，在吊销应用凭证的同一事务内卸载所有租户的 ToA 模块并清除绑定。
- **授权和审计** 管理层级 L2 的入口及指标代理要求 `toa:view`，租户管理员和运营内置角色包含此权限。机构绑定写入要求 `toa:edit`，默认仅租户管理员拥有。自定义角色使用原有 RBAC，仅租户范围角色可使用机构级授权。无权返回 403，未启用、已下线及跨租户返回 404。L1 仅见挂载元数据，L2 绑定事件进入本租户审计。挂载启停沿用平台及目标租户审计，事件详情无机构 ID 或 Bearer。
- **机构映射** 每个租户对应一个 ToA 机构，同一机构仅能绑定一个租户。配置保存在 `app_mounts`，服务 Bearer 使用租户作用域 KMS 信封加密，纳入密钥轮换，API 响应和校验错误均不回显令牌。未配置时页面显示「未绑定机构」。使用版本号和 PostgreSQL 行锁处理并发写入。
- **接口** `GET/PUT /api/v1/platform/tenants/{tenant_id}/app-management/toa` 管理挂载，`GET/PUT /api/v1/app-management/toa` 读取绑定状态和保存机构配置。三条 `GET /api/v1/app-management/toa/metrics/{usage,renewal-difference,upsell-conversion}` 基于当前租户解析机构和 Bearer，转发 08-D 允许的月份和范围筛选。BeeWork 不保存指标结果。部署侧通过 `TOA_BASE_URL` 指定可信的 ToA 服务地址，Console 操作者不能修改上游地址。
- **改动文件** App 管理 ORM、API、schema、ToA HTTP 客户端、注册表下线及 KMS 轮换接线、RBAC、控制台页面和中英文文案。迁移 `0106_app_management` 接在 `0105_workbench_policy` 之后，支持降级。
- **外部联验** 使用独立本地 ToA 服务 `b95078a`（08-D 实现 `c3604d6`）和通过 ToA API 创建的两家测试机构。三项指标均返回 HTTP 200，调用方传入的机构及 Bearer 无法替换租户绑定，跨机构团队返回 404，错配令牌返回 502 且不回显。当前 08-B 源数据可用性、T-205 指标页面及 JA-06 对账仍由对应任务验收。
- **后端验证** 隔离 `docker compose up -d` 启动依赖，Ruff 0.14.0 `check .` 通过。`./scripts/test-postgres.sh` 升到 head、schema 比对、降到 base、再升到 head 均通过。标准测试源全量 **2,413 通过、0 失败、0 跳过**。首轮浏览器用的 15173 源导致两条写死 5173 的既有认证用例失败，两条用例回归和默认 5173 源的完整重跑均通过。应用管理、注册表、KMS 和 PostgreSQL 并发定向 **83 项通过**。另在 PostgreSQL 实测租户密钥轮换和应用下线清理均成功。
- **前端验证** `npx tsc -b`、`npm run lint`、`npm run build`、`npm run i18n:check` 及 `npm run test:renderer` 通过，lint 有 10 个既有警告，构建有体积提示。`npm run style:check` 仍报原有 `App.css` 第 5124、5130、5271、5288、5293 行的 5 处固定字号，本次变更范围内未引入固定字号。Chrome 实测 L1 租户详情应用管理和 L2 ToA 页在 1440、768、390 像素及 200% 缩放下无整页横向溢出，校验失败保留输入，重试保存、刷新、未绑定、无权直达、确认停用和键盘焦点均正常。390 像素英文长机构 ID 可换行，表单说明、边界和主按钮实测对比分别为 5.36、5.36 和 8.48。
- **隔离环境** 浏览器联调使用 15173，隔离 Compose 项目已执行 `docker compose down`，4 个卷保留。退出后常驻 5173 HTTP 200。

### BC-02-C 第 2 轮（Code Review 自审）

- **阶段** Code Review 自审
- **执行者** Codex（GPT-6）
- **日期** 2026-12-12
- **结论** 通过
- **状态** 待验收
- **Findings** 无。
- **记录** 复核 L1/L2 权限边界、双层审计、版本冲突、解绑时的锁顺序、校验错误脱敏和 08-D 代理的租户凭证注入。全局样式检查的基线例外记录在第 1 轮。

### 缺口 01 · 应用接入与发布基线回填

- **阶段** 跨仓规格回填，待文档验收。
- **执行者** Codex。
- **日期** 2026-12-13。
- **结论** BC-02、REL-02/03 与 JA-05 的跨仓责任和四用例已登记。Runtime 接入与发布验收另行取证。
- **记录** 以 ZhiDeck `c42b232` 与 ToA `1fa0607` 为基线。变更限于文档，运行签收继续按各工单执行。[ToA M1 两仓接口与联合验收基线 v1](https://github.com/zhip85/ToA-Agent-Assistant/blob/dae75cc775b797e698de04943b06665b599a455f/docs/tasks/m1-cross-repo-contract.md)。


### 派单 167 返修

- **阶段** 180 验收发现返修。
- **执行者** Codex。
- **日期** 2026-12-13。
- **结论** 已补齐 BC-02-B 的步骤传输、去重键、并发回执、异参和计量约定。Runtime 生产提供端仍在 BC-02-B 待开发。
- **记录** ToA 端专项含 PostgreSQL 真并发验证。ZhiDeck 本轮同步接口规格和验收要求。

### 派单 167 复验

- **阶段** 只读复验。
- **执行者** Copilot CLI（`mai-code-2-flash`）。
- **日期** 2026-12-13。
- **结论** 通过，高危 0 项。
- **记录** BC-02-B 规格和开发状态与 ToA 的步骤去重及回调契约一致。生产端交付由 BC-02-B 独立验收。

### BC-02-C 第 3 轮（一键开通）

- **阶段** 开发，待验收。
- **执行者** Codex（GPT-6）。
- **日期** 2026-12-15。
- 平台管理员在租户详情的「应用管理」点击「启用 ToA 应用」。首次启用时，`PUT /api/v1/platform/tenants/{tenant_id}/app-management/toa` 在同一事务注册全局 `app_key=toa`、启用目标租户挂载并写入审计。两个租户并发首次开通时共享同一个应用条目，各自获得独立挂载。
- 沿用既有应用与挂载表及 `row_version`。同名冲突和已下线应用返回 409。租户不可写、资源不存在或请求失败时回滚注册和挂载。平台与租户访问权限及审计沿用 BC-02-A/C。部署侧通过 `TOA_BASE_URL` 提供 ToA 地址，租户授权管理员在 ToA 应用页绑定机构及机构运营 Bearer。应用凭证按现有签发接口使用试点指定渠道。
- 隔离联验通过浏览器首开、刷新确认持久化、停用确认取消，检查 1440、768、390px 和缩放。实连 ToA 后三项指标接口均返回 200。应用凭证绑定验证返回 200，错租户或渠道返回 403，全局下线后旧凭证返回 401。租户停用后清除机构绑定，再启用需要重新绑定。
- PostgreSQL 17.12 迁移升降级及 schema 检查全部通过。注册与挂载专项 69 项通过。全量首轮 2,269 项通过，17 个测试类因隔离容器漏挂测试脚本在初始化时报错。补挂载后重跑这些类，148 项通过。合计 2,417 项通过、0 跳过。Ruff 0.14.0、前端类型检查、构建、lint、i18n、renderer 和 29 项前端测试通过。全局样式检查报告基线的 5 处字号。详细日志见 `/private/tmp/zhideck-t204-postgres.log` 和 `/private/tmp/zhideck-t204-coverage-rerun.log`。
- `/app-calls/scenes`、Runtime 计量及回调待 BC-02-B。REL-02、REL-05 和 JA-05 仍需分别验收。

### BC-02-C 第 4 轮（验收，派单 272）

- **阶段** 验收（派单 272，ToA 应用注册打通）。
- **执行者** GitHub Copilot CLI 1.0.125（只读复核），验收驱动 Claude Code。
- **日期** 2026-12-15。
- **结论** **通过，转已完成。** 送验提交 `4d7e4ed`、`2050d76`（diff `b191adc..HEAD`）。高危 0、中危 0、低危 0，Findings：空。
- **记录** Copilot CLI 静态复核：首次启用在同一事务注册全局 `app_key=toa`、启用租户挂载并写审计（`app.created`、`app_mount.enabled`）；并发首开经唯一键冲突回滚重取，共享应用条目、各自独立挂载，加锁顺序先应用后租户；名称被占与已下线应用分别返回 409；租户不可写、不存在或请求失败时回滚且审计不残留（有用例断言）；平台写走 PlatformAdmin 与 CSRF，租户侧 `toa:view`/`toa:edit` 边界沿用；审计详情不含 Bearer；沿用 `row_version` 乐观锁，过期返回 409；`TOA_BASE_URL` 仅部署侧配置；本轮无新增迁移，`0106` 可降级不受影响；前端仅放开未注册态「启用」入口并同步中英文案。Copilot 环境无 uv/python，未重跑测试（第 3 轮开发已通过专项 69 项与全量 2,417 项）。

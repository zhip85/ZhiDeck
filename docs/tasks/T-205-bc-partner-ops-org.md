# T-205 合作应用 管理模块·运营与组织（PLAN BC-03）

**版本**：MVP　**状态**：待验收（指标总览切片）

由派单 032 注册，038c 第 2 轮按[新版 PLAN](./PLAN-beework-workbench-portal-console.md)同步。PRD 口径以 PLAN 第一节为准。

## 依赖与外部条件

- 本仓前置：T-204/BC-02-A、T-204/BC-02-C。
- 外部条件：TA-BE-01、TA-BE-06-A、TA-BE-08-D。指标总览采用 ToA 已交付的 FX-METRIC-1 v1.1 查询契约，JA-06 正式对账仍需真实机构关闭月快照。

## 目标、范围与验收

**BC-03 合作应用 管理模块·运营与组织**（MVP）：运营总览（三项指标：代理人助手使用率、续保率差值、加保/升档转化率）、机构/团队/成员管理、代理人账号管理（启用/停用）。依赖：BC-02-A、BC-02-C、TA-BE-01、TA-BE-06-A、TA-BE-08-D。
- AC-BC03-1 总览三项指标与 FX-METRIC-1 v1.1 的预期值逐项一致。页面按上海自然月显示 08-D 返回值，续保差值使用百分点。遵循 ToA 返回的 N/A 和质量标记。区分有效的零、零分母和来源缺失，并披露缺失来源。使用率、续保和转化的数值复算见 ToA 08-C/D，完整对账通过 JA-06 取证。
- AC-BC03-2 机构/团队/成员增改：成功、校验失败、无权（无应用模块权限点）→ 403、跨租户 → 404，各一条。
- AC-BC03-3 代理人停用（口径以 合作应用 PLAN TA-BE-01 的统一停用规则为准，不得以「拒绝登录」实现）：控制台停用操作成功并留审计；停用前签发的旧令牌失效；停用账号的业务调用被拒；经身份校验后本人历史可读、个人数据可导出。后三项由 T-204/JA-05 用例 4 联调取证；T-205 本仓部分（停用操作、账号状态与审计）先签收，联调结论回填本条。非法账号状态变更被拒，无模块权限 → 403，跨租户 → 404，保留账号状态与审计。
- AC-BC03-4 每个写操作有审计。
- AC-BC03-5 运营待办台（v6 B1-2，MVP，046-08）：页面展示需运营处理的待办事项并可跳转处理入口；事项类型与数据来源由 TA-BE-06-A 提供，具体事项类型清单待产品确认。验收：数据来自接口而非前端本地状态；无应用模块权限点 → 403；跨租户 → 404。

适用 PLAN 第六节的分组说明、第八节页面映射及第九节验收总则。涉及写操作，逐接口记录成功、校验失败、无权与跨租户用例及留证。产品待确认问题按第十一节及 合作应用 PLAN 第九节关闭。

## 子交付物登记

依赖点名子编号时，以该子项完成为准。联合验收和发布项各自签收。

| 编号 | 交付物 | 期次 | 本仓前置 | 外部条件 | 状态 |
|---|---|---|---|---|---|
| T-205/JA-06 | 三项指标端到端联验 | MVP | T-205/AC-BC03-1 | TA-BE-02-R、TA-BE-03-A/C、TA-BE-08-A～D；FX-MATCH-1 金标和真实机构 08-B 快照待签，FX-METRIC-1 v1.1 已定稿 | 待验收（机构合成快照已对账，正式数据待验） |

### JA-06 三项指标端到端联验

- **JA-06 三项指标端到端**（MVP，跨仓）：样本导入 → 人单匹配 → 使用与业务结果事件 → 指标计算 → BC-03 总览展示，与 FX-METRIC-1 逐项对账。

#机构样例三项已对账（使用率 50.0%／1/2，续保差值 −50 个百分点，转化率 50.0%／1/2）。真实 FX-MATCH-1 金标、03-C 对账和正式 08-B 关闭月快照仍待签收。[ToA 162 盘点的 JA-06 样例](https://github.com/zhip85/ToA-Agent-Assistant/blob/1fa0607/docs/tasks/m1-vertical-loop-gaps.md#ja-06-样例对账)。

AC-BC03-3 的本仓前置为 BC-02-C 签收。控制台使用 ToA 脱敏名册和机构绑定执行停用，留存操作者、结果和 ToA 返回的同一操作 ID；本仓成功、非法状态、403 和 404 先签。ToA 的停用底座已存在，仍需补脱敏名册及本人历史读取、个人导出持久审计。JA-05 用例 4 分别留停用、历史读取、个人导出的操作 ID 与结论。[ToA M1 两仓接口与联合验收基线 v1](https://github.com/zhip85/ToA-Agent-Assistant/blob/cd4abbcc571348414623ed67cf68ccf9c8ebe543/docs/tasks/m1-cross-repo-contract.md)。

## 指标闭环演示

演示以 JA-06 第三跑已贯通的 08-A → 08-C → 08-D → BC-03 为基线。在隔离环境加载 FX-METRIC-1 v1.1 合成使用事件，打印三项指标并保存页面缺源披露截图。执行后保留隔离卷，复核常驻 Web 5173。

### 演示数据包与重置

基于已验收的派单 136，将机构、团队、代理人及保单样例作为入仓数据包，通过真实业务接口一键导入独立演示栈。首次准备完成后，一键清除该演示项目的状态并恢复种子基线，目标 60 秒内可重新打开演示。验证须覆盖重复重置、演示期间写入的清除、原冒烟链路及常驻 5173 HTTP 200。

### 对外演示讲稿与截图包

复用已验收的演示数据包，在隔离栈运行指标链路，截取 BC-03 三卡总览与缺源披露视图。交付 10 分钟对外讲稿，按场景、机制、三项指标、披露口径展开。讲稿与截图入仓 docs/demo。关闭隔离栈时保留卷，并复核常驻 Web 5173 返回 HTTP 200。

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
- 结论：046-02、046-08（B1-2 条款）的 BeeWork 侧已改，待 046 复验；业务任务状态保持待开发。
- 记录：AC-BC03-3 按 TA-BE-01 统一停用规则改写（旧令牌失效、业务调用被拒、校验身份后本人历史可读可导出），删去「拒绝小程序登录」通过条件；AC-BC03-1 的口径引用由不含 N/A 规则的「合作应用 PLAN 第五节」改指 TA-BE-08 条款；新增 AC-BC03-5 登记运营待办台。仅文档，无迁移或接口实现，无真实第三方引擎实跑。遗留：运营待办台的事项类型清单待产品确认。

### 第 3 轮

- 阶段：056 复验返修（文档；合作应用 合并基线返修第二轮）
- 执行者：AWS Quick（Balanced 模式，经本地 CLI）
- 日期：2026-12-05
- 结论：046-06 的 BeeWork 侧口径已收紧，待复验；业务任务状态保持待开发。
- 记录：AC-BC03-1 不再把 N/A、零分母、同日生效当作已定规则，改为候选待产品确认，并写明 FX-METRIC-1 输入与期望未补齐前不得关单；FX-METRIC-1 的样本结构与规则修订见 合作应用 补丁（056 返修）。仅文档，无迁移或接口实现，无真实第三方引擎实跑。遗留：零分母显示规则、同日生效口径、FX-METRIC-1 输入与期望待产品确认。

### 第 4 轮

- 阶段：BC-03 指标总览接线前置核查
- 执行者：Codex（GPT-6）
- 日期：2026-12-12
- 结论：阻塞。ToA 派单 124 已交付 08-D 查询，ZhiDeck 的 BC-02-C 挂载与授权前置尚未交付。
- 记录：按 ToA 分支 `task/ta-be-08-d` 的 `.result`（`b95078a`，实现 `c3604d6`）核对三条 GET；指标专项复跑 32 通过、0 失败、0 跳过（查询 12、计算 20，含 FX-METRIC-1 11/11）。常驻 5173 首页 HTTP 200。页面、ZhiDeck 接口、迁移、新增测试均为 0，前端构建与跨仓联验未执行。本轮未启动隔离 Compose 项目或连接真实第三方引擎。

### 第 5 轮

- 阶段：开发——BC-03 指标总览接入 08-D（130 中止后续完）
- 执行者：Claude Code（GLM-5.3-flash）
- 日期：2026-12-12
- 结论：开发完成，进入待验收。指标总览切片已实现并通过全部完成检查；JA-06 完整对账仍待 08-B。
- 记录：
  - 前端新增 `frontend/src/pages/app-management/ToAMetricsOverview.tsx`，挂载在 ToA 应用页（`ToAApplicationPage.tsx`）。按上海自然月查询 ZhiDeck 代理 `GET /api/v1/app-management/toa/metrics/{usage,renewal-difference,upsell-conversion}`（T-204/BC-02-C 交付的 08-D 代理），三项指标卡片并列展示：使用率与转化率显示比率值及分子/分母计数，续保差值显示百分点并披露观察性口径、两组续保率、未知率、缺到期日率、未匹配率与「数据不完整／结果不可信」质量标记。区分有效零值、零分母（N/A + 专用说明）与 `source_unavailable`（N/A + 按契约逐项披露 `missing_sources`），单卡失败保留其余两卡并可重试。中英文案齐全（`settings.json` 的 `toa.metrics` 命名空间，缺失来源键与 ToA 契约 5 个枚举一一对应）。
  - ZhiDeck 侧不落任何 ToA 数据：代理读取即返回（`Cache-Control: no-store`），无新迁移、无新表，Bearer 沿用 BC-02-C 的租户 KMS 信封加密且不回显。
  - 验证（隔离 Compose 项目 `t205-metrics-r2`，实连 ToA `main@50e1834` 本地起的服务注入 08-D 合成事实快照）：Ruff 0.14.0 通过；PostgreSQL 迁移升降级 + schema 检查 + 全量 **2413 通过、0 失败、0 跳过**（含 `test_app_management` 26 项，覆盖指标代理的租户绑定转发、403/404/409、Bearer 不泄露与 502）；Web `tsc -b`、lint（10 条既有警告，均在无关文件）、build、i18n（31 命名空间）、renderer 通过；`style:check` 仅既有 5 处 `App.css` 基线问题；真实 Chrome 浏览器检查 9/9 组通过（5173 origin 路由到隔离构建、未绑定不发请求、真实计算 50.0% 使用率 / +100 pp / 100.0% 转化、越界团队与跨租户 404、真实零值与缺源 N/A、零分母、上游 403 错误与无刷新恢复、单卡失败其余可见、英文 1440/768/390 视口与 200% 缩放布局、键盘焦点提交、对比度 focus 11.2 / 正文 ≥4.5）。
  - 数据不落 ZhiDeck 库复核：三项响应仅由代理透传给前端，无任何 `AppMount` 以外写入路径；`query_metrics` 每次实时调用 ToA。
  - 隔离项目 `t205-metrics-r2` 收尾 `docker compose down`（未加 `-v`），卷保留；常驻 `http://localhost:5173/` 复核 HTTP 200。
  - 遗留：JA-06 完整对账待 ToA 08-B 权威快照（续保与转化当前只能验证缺源披露与注入快照路径）；本切片未包含 AC-BC03-2/3/5 的机构/成员/代理人管理页面（属 BC-03 其余子项，不在本轮范围）。

### 第 6 轮

- 阶段：JA-06 端到端联验第三跑（ToA 侧派单 131/132 后续，本单推送收官）
- 执行者：Claude Code（GLM-5.3-flash）
- 日期：2026-12-12
- 结论：API 级联验与 BC-03 页面实测全部通过。JA-06 的 08-B 完整对账仍待权威快照（既有缺口，已在下方标明）；推送判定按 08-B 不阻塞的验收口径执行。
- 记录：
  - 样本贯通：FX-METRIC-1 v1.1 的 2026 年 10 月样例，经真实服务链 08-A → 08-C → 08-D → ZhiDeck 代理 → BC-03 页面（隔离 Compose 项目 `t205-ja06`，本分支 `c73037a`，实连 ToA `main@d0b06a2` 本地起的服务，端口 18083，`TOA_BASE_URL=http://host.docker.internal:18083`）。
  - ToA 侧（`POST /v1/usage-events` 由两位激活代理人会话真实上报 8 条）：U04a/U04b 同源键去重为同一 `event_id`，窗口 `[2026-10-01, 2026-11-01)` 上海时间查询 `GET /v1/ops/{org_id}/metrics/usage` 返回使用率 **1/2＝50.0%**、激活率 **2/2＝100%**、去重事件数 **7**（8 条上报、1 对重复）；空团队零分母返回 `available`＋N/A；无令牌 401、伪造令牌 403。
  - ZhiDeck 代理（平台注册 `app_key=toa` → L1 挂载 → L2 绑定机构 ID 与运营 Bearer）：三条 `GET /api/v1/app-management/toa/metrics/*` 均 **200**，`scope.org_id` 与绑定机构一致，`Cache-Control: no-store`，Bearer 不回显；未知团队 404、非法月份 422 经代理透传。
  - 续保与转化：默认事实提供方无 08-B 快照，两卡返回 `source_unavailable` 与三项缺源（续保：续保结果／到期时点保单台账／保单归属快照；转化：保单归属快照／可归因触达／已确认的加保及升档结果），分子分母与差值为 `null`、`is_na=true`。
  - BC-03 页面实测（真实 Chromium，Playwright）：三卡并列渲染，使用率卡显示 **50.0%** 与 **1 / 2**；续保与转化卡显示 N/A 并逐项披露缺源；统计月份行显示「当前统计月份 2026-10（Asia/Shanghai）」；无页面错误。截图 `/private/tmp/ja06-3rd/bc03-metrics.png`。
  - 复核：ToA 后端全量（强制 PostgreSQL）**103 通过、0 失败、0 跳过**；指标专项 **32 通过**。隔离栈 web 15173 与常驻 5173 互不干扰，常驻 `http://localhost:5173/` HTTP 200。
  - 已知缺口（不阻塞推送，按既定验收口径）：08-B 权威快照未接线，续保差值与转化率的数值级对账（FX-METRIC-1 样例的 −50 个百分点、1/2 转化等）只能经 ToA 08-C 计算 11/11 夹具与注入快照取证，页面数值级展示待 08-B 后复验。

### 第 7 轮

- 阶段：指标闭环演示开发
- 执行者：Codex（GPT-6）
- 日期：2026-12-12
- 结论：隔离冒烟通过，演示交付待验收。
- 记录：一条命令启动真实 ToA 与 ZhiDeck，导入并匹配 7 张样例保单，8 条 08-A 查保单事件全部通过单据核验且去重后为 7 条。ToA 08-D 和 ZhiDeck 代理三条指标查询均 HTTP 200，与 Chromium 的 BC-03 页面响应及显示一致。页面使用率 50.0%（1/2），续保和转化为 N/A，各披露 3 项缺源。实跑项目 `toa-demo-b5a72c52a8` 已执行 `docker compose down`，5 个卷保留，常驻 5173 HTTP 200。

### 第 8 轮

- 阶段：指标闭环演示 Code Review（自审）
- 执行者：Codex（GPT-6）
- 日期：2026-12-12
- 结论：通过，演示交付待验收。
- Findings：无。
- 记录：核对每轮唯一 Compose 项目、回环端口、常驻端口拒用、失败退出后的项目清理、独立数据卷、凭证不回显及截图内容。实跑成功与失败路径均确认常驻 5173 HTTP 200。

### 第 9 轮

- 阶段：指标闭环演示异构验收（派单 136）
- 执行者：GitHub Copilot CLI（mai-code-2-flash）只读评审，Codex（GPT-6）实跑复核
- 日期：2026-12-12
- 结论：通过，演示交付置为已完成。
- Findings：无。
- 记录：评审远端任务分支提交 `251e762`。复跑 `./docs/demo/toa-metrics/smoke.sh`，真实 ToA、ZhiDeck 代理和 Chromium 页面三项结果一致。8 条事件去重为 7 条，使用率 50.0%（1/2），续保和转化为 N/A 且各披露 3 项缺源。截图与 JSON 均已生成。隔离项目 `toa-demo-f12e8e3f66` 已关闭，5 个卷保留，常驻 5173 返回 HTTP 200。用 `TOA_DEMO_WEB_PORT=5173` 验证脚本拒绝占用常驻端口，退出码为 2。Shell 和 Node 语法检查及 `git diff --check` 通过。

### 第 10 轮

- 阶段：演示数据包与一键重置开发
- 执行者：Codex（GPT-6）
- 日期：2026-12-12
- 结论：通过，演示数据包待验收。
- 记录：以派单 136 为基线，将 1 个合成机构、1 个团队、2 位代理人、7 张保单入仓。通过真实 API 导入并匹配保单、激活代理人及挂载 ZhiDeck 模块。两次重置耗时 41.31 秒、40.71 秒，均恢复种子基线，演示后写入的机构、团队、缓存及上传文件已清除。

### 第 11 轮

- 阶段：演示数据包与一键重置 Code Review（自审）
- 执行者：Codex（GPT-6）
- 日期：2026-12-12
- 结论：通过，演示数据包待验收。
- Findings：无。
- 记录：核对独立 Compose 项目、回环端口、Docker 实例与运行目录匹配、并行命令互斥和重置后的凭证更新。常驻 5173 禁用为演示端口，普通目录不能用作重置目标，两项均返回退出码 2。实跑中常驻 Web 容器 ID 和启动时间一致。


### 第 12 轮

- 阶段：演示数据包与一键重置异构验收（派单 141）
- 执行者：GitHub Copilot CLI（mai-code-2-flash）只读评审，Codex（GPT-6）独立复核
- 日期：2026-12-12
- 结论：不通过，演示数据包进入返修中。
- Findings：
  1. **141-01（中，阻塞验收）** · `docs/demo/toa-metrics/demo.sh:26–31,85–96,154–159`、`docs/demo/toa-metrics/smoke.cjs:82–95,181–187`。脚本接受远端 Docker 连接，但将浏览器和 API 客户端指向运行脚本机器的 `127.0.0.1`。本机相同端口若有服务，导入或登录请求会发给该服务。ZhiDeck 登录遇到错误演示密码也会提交失败计数，已存在的活跃账号还会留下失败活动记录（`backend/src/zhideck/api/auth.py:68–98`）。Copilot 提出该项。替代 Docker 和 Node 捕获了远端连接下仍指向本机的两个 API 地址，未发出业务请求。复验时应在发送请求前拒绝远端连接，或证明目标端口属于本次演示栈。
  2. **141-02（中，阻塞验收）** · `docs/demo/toa-metrics/demo.sh:37–56,89–96,124–126,131–142`。状态文件未绑定生成时的项目标识，Docker 删除目标只取当前目录名。将完整演示目录改名为另一个符合格式的名称后，原状态仍通过校验。替代 Docker 捕获到 `down` 和 `down --volumes` 都按新名称执行。如果新名称对应另一个现存项目且匹配该 Compose 配置，可能停止其服务并删除同名项目卷。复验时应覆盖复制、改名和过期状态，并在删除前核验 Docker 资源归属。
- 记录：评审远端原提交 `6e0a1a6`，Shell 和 Node 语法检查及 `git diff --check` 通过。两项复现均使用替代命令，未执行真实删除或发送业务请求。常驻 5173 HTTP 200，Web 容器 ID 和启动时间与验收前一致。

### 第 13 轮

- 阶段：演示数据包与一键重置返修（派单 144、147 二跑）
- 执行者：Codex（GPT-6）
- 日期：2026-12-12
- 结论：两项已修复，转待复验。
- 记录：
  1. **141-01 已修复**。[`demo.sh`](../demo/toa-metrics/demo.sh) 固定 Docker Unix socket，核对本轮发布的两个回环地址以及 HTTP 200 和随机目标响应头，通过后才启动业务客户端。[`compose.yaml`](../demo/toa-metrics/compose.yaml)、[`vite.demo.mts`](../demo/toa-metrics/vite.demo.mts) 和 [`toa_demo.py`](../demo/toa-metrics/toa_demo.py) 注入并返回本轮标记。二跑补齐显式 `default` context 同时指定远端 `DOCKER_HOST` 和探测返回重定向两条拒绝路径。
  2. **141-02 已修复**。[`demo.sh`](../demo/toa-metrics/demo.sh) 使用固定 Compose 项目名，状态绑定原始绝对目录、仓库和 Docker 实例。重置核验容器、默认网络和白名单卷的归属，只精确删除匹配卷。Compose 覆盖配置声明各资源标签，普通 `down` 保留卷。
  3. [`test_demo.py`](../demo/toa-metrics/test_demo.py) 18 项通过，覆盖远端、错误目标、改名或复制目录、外来资源和卷白名单等路径。真实 Docker CLI 的远端配置复核返回退出码 2。代码提交 `fe73dd7`。

### 第 14 轮

- 阶段：演示数据包与一键重置 Code Review（派单 147 二跑）
- 执行者：GitHub Copilot CLI（mai-code-2-flash）只读评审
- 日期：2026-12-12
- 结论：通过，继续隔离环境实跑复验。
- Findings：无新增。
- 记录：审阅任务分支 `fe73dd7`。141-01 验证远端拒绝和 HTTP 目标归属逻辑，141-02 验证固定项目、状态绑定、逐卷归属与关闭保卷逻辑。两项均认定已修复，原始 verdict 为 `PASS`。

### 第 15 轮

- 阶段：演示数据包与一键重置复验（派单 147 二跑）
- 执行者：Codex（GPT-6）
- 日期：2026-12-12
- 结论：通过，演示数据包已完成。
- 记录：
  1. **141-01 已修复**。真实 Docker CLI 在显式 `default` context 与远端 `DOCKER_HOST` 组合下退出 2。定向测试验证绑定、响应标记和重定向异常时业务客户端未启动。真实隔离环境首次导入及 Chromium 冒烟通过。
  2. **141-02 已修复**。替代命令测试覆盖改名、复制、过期状态、不同 Docker 实例、外来资源、额外卷及环境变量覆盖。真实栈连续两次重置各用 45 秒、42 秒，均生成新机构并清除预置的 PostgreSQL 表、Valkey 键和上传文件。两套演示各用普通 `down` 收尾，各保留 5 个卷。
  3. 未发现新问题。常驻 5173 HTTP 200，七个常驻容器的 ID 和启动时间与复验前一致。

### 第 16 轮

- 阶段：对外演示讲稿与截图包开发
- 执行者：Codex（GPT-6）
- 日期：2026-12-12
- 结论：通过，对外演示讲稿与截图包进入待验收。
- 记录：复用演示数据包完成独立实跑，2026-10 的使用率为 50.0%（1/2）。续保与转化均为 N/A，各披露三项缺失来源。已交付 10 分钟讲稿、BC-03 三卡总览截图和缺源披露特写。验证及收尾见下方完成记录。

### 第 17 轮

- 阶段：对外演示讲稿与截图包 Code Review（自审）
- 执行者：Codex（GPT-6）
- 日期：2026-12-12
- 结论：通过，维持对外演示讲稿与截图包待验收。
- Findings：无。
- 记录：逐项比对讲稿、两张截图和本轮 08-D 响应。讲稿区分缺源、零分母和有效零值，并将续保差值解释为观察性比较。两张截图均与本轮 Chromium 原图裁切的像素一致，逐图检查未包含账号、机构 ID 或令牌输入区。讲稿与入口文档相对链接通过，四段连续覆盖 10 分钟。


### 第 18 轮

- 阶段：对外演示讲稿与截图包异构验收（派单 152）
- 执行者：GitHub Copilot CLI（mai-code-2-flash）只读评审，Codex（GPT-6）独立复核
- 日期：2026-12-12
- 结论：不通过，讲稿与截图包转返修中。
- Findings：
  1. **152-01（中，阻塞验收）** · `docs/demo/toa-metrics/presenter-script.md:28,38,52`、`docs/demo/toa-metrics/README.md:6–7`。口播、图片替代文本及对外材料索引使用内部模块编号「BC-03」，外部观众可能误把该编号当成界面入口，实际页面名称为「指标总览」。两张截图画面本身均无该编号。
  2. **152-02（低）** · `docs/demo/toa-metrics/presenter-script.md:26,30,34`。口播以「业务接口」「上报时核验」「去重」「归并」描述计数过程，外部听众需要先理解实现术语才能区分业务记录数和使用人数。可以直接说明如何合并当天的重复记录，以及如何按人统计月度使用。
- 记录：Copilot 对远端提交 `afbc91f238130a417e92f6845cf6c6bbcb3f9b2a` 的讲稿及两张 PNG 给出 `FAIL`。逐图复核确认上海自然月、使用率 50.0%（1/2）、续保与转化 N/A 及各三项缺源与讲稿相符。讲稿区分有效零值、零分母和缺源，并说明续保差值是观察性比较。Copilot 另将「ZhiDeck 控制台」判为内部代号，复核仓库公开 README 确认 ZhiDeck 是产品名，该项不列为返修发现。提交差异检查通过，常驻 5173 返回 HTTP 200。本轮只读核验交付物，沿用第 16 轮实跑证据。


### 第 19 轮

- 阶段：对外演示讲稿与截图包返修（派单 154）
- 执行者：Codex（GPT-6）
- 日期：2026-12-12
- 结论：两项 findings 已处理，讲稿与截图包转待复验。
- 记录：
  1. **152-01 已修复**。讲稿正文、两处图片替代文本、对外索引、指标表和冒烟说明统一使用「指标总览」，两张交付图片改名为 `metrics-overview.png` 和 `metrics-disclosure.png`，同步更新链接。演示手册移除其他内部联调与任务编号，保留实际操作命令。
  2. **152-02 已修复**。讲稿用「同一天查同一张保单的重复记录合并成一条」解释八条记录如何合为七条，并单独说明月度使用人数按人统计。涉及 `docs/demo/toa-metrics/presenter-script.md`。


### 第 20 轮

- 阶段：对外演示讲稿与截图包复验（派单 154）
- 执行者：GitHub Copilot CLI（mai-code-2-flash）只读评审，Codex（GPT-6）复核
- 日期：2026-12-12
- 结论：不通过，讲稿与截图包转返修中。
- 记录：复验远端提交 `eb82796`。152-01 的对外 Markdown、两张交付截图及其文件名已修复。152-02 已修复。截图中的统计月份、指标数值及缺源说明与讲稿一致。
- Findings：
  1. **154-01（中，阻塞验收）** · `docs/demo/toa-metrics/smoke.cjs:208–210`、`docs/demo/toa-metrics/demo.sh:192`。冒烟实跑仍用内部编号命名可导出的截图，并在终端输出该编号。演示人员从证据目录取图时仍会带出旧名称。


### 第 21 轮

- 阶段：冒烟截图导出返修（派单 154）
- 执行者：Codex（GPT-6）
- 日期：2026-12-12
- 结论：154-01 已处理，讲稿与截图包转待复验。
- 记录：`smoke.cjs` 生成 `metrics-disclosure.png` 并以「指标总览」报告结果，`demo.sh` 导出同名截图，演示 README 记录该名称，`test_demo.py` 断言导出文件名及内容。

### 第 22 轮

- 阶段：对外演示讲稿与截图包复验二跑（派单 156）
- 执行者：GitHub Copilot CLI（mai-code-2-flash）只读复验，Claude（GLM）核对并记录
- 日期：2026-12-13
- 结论：通过。152-01、154-01 均已修复，无新增 findings，讲稿与截图包转待验收（合入）。
- 记录：复验对象为任务分支 tip `d27bc3a`（与 `origin/task/T-205-toa-demo-kit` 一致），纯文档复验，未启动隔离栈。日志 `/private/tmp/beework-156-recheck/copilot.log`。
  1. **152-01 RESOLVED**：`presenter-script.md` 全文及两处图片替代文本（图 1 `metrics-overview.png`、图 2 `metrics-disclosure.png`）、`demo/toa-metrics/README.md` 材料索引与冒烟说明均使用「指标总览」，无 `BC-xx` 残留。
  2. **154-01 RESOLVED**：`smoke.cjs:208` 截图名 `metrics-disclosure.png`、`:210` 输出「指标总览」；`demo.sh:192` artifact 列表同名；`test_demo.py:265` 断言导出文件名一致。
  3. **同类残留扫描**：对外五文件（讲稿、演示 README、`smoke.cjs`、`demo.sh`、`smoke.sh`）无内部编号残留；源码内 ToA fixture 路径及版本串 `FX-METRIC-1 v1.1`、ToA 提交哈希为上游契约必要引用，不计残留。
  4. 交付截图 `metrics-overview.png`、`metrics-disclosure.png` 与讲稿／README 链接一致。

## 指标闭环演示完成记录

- 改动集中在 [演示目录](../demo/toa-metrics/README.md)，包含入口脚本、Compose 覆盖配置、ToA 镜像构建文件、演示身份适配器及 Playwright 断言。沿用现有保单导入、匹配、08-A、08-D、应用挂载和机构绑定接口，无新增接口或迁移。
- 演示使用 ToA `23df1ac` 真实 API 和 PostgreSQL。两位合成代理人的微信、手机号及腾讯实名回执由演示专用身份适配器提供。LiteLLM 随隔离栈启动并通过健康检查，指标链路未发起模型调用。
- 验证包含 `./docs/demo/toa-metrics/smoke.sh`、脚本语法及 `git diff --check`、Ruff 0.14.0、Web 容器内 `npx tsc -b && npm run lint && npm run build`。前端保留既有 lint 和 Vite 警告。`./scripts/test-postgres.sh` 的迁移升降级和 schema 检查通过，PostgreSQL 全量 2413 通过、0 失败、0 跳过。
- 遗留为 JA-06 的 08-B 权威快照数值级对账。

## 问题

1. ~~基线 `origin/main@8442745` 的 T-204/BC-02-C 仍为待开发~~ **已解决（第 5 轮）**：BC-02-C 已在任务分支 `task/T-204-bc02c`（`080f670`）交付并合入本分支基线，`app-management` 挂载、`toa:view`/`toa:edit` 权限、下线解绑均可用。
2. ~~08-D 要求运营 Bearer 而契约未定义租户映射与凭证交接~~ **已解决（第 5 轮）**：BC-02-C 以迁移 `0106_app_management` 持久化租户到机构的绑定，服务 Bearer 按租户 KMS 信封加密；ZhiDeck 代理从绑定注入机构与 Bearer，`TOA_BASE_URL` 配置服务地址。
3. 08-B 的权威快照尚缺。页面已依据 `data_status=source_unavailable` 和 `missing_sources` 披露续保与转化指标缺失并显示 N/A，保留零分母与未知计数的区别。JA-06 完整对账待 08-B 接线。

## 演示数据包与重置完成记录

- 改动集中在[演示目录](../demo/toa-metrics/README.md)，新增入口 `demo.sh` 与 `seed-data.json`，更新 Compose、身份适配器、136 冒烟入口及运行手册。沿用 ToA 组织、激活、导入、匹配、08-A、08-D 以及 ZhiDeck 挂载和绑定接口，新增迁移和接口均为 0。
- `demo.sh seed`、`demo.sh reset <演示目录>` 连续两次及 `demo.sh down <演示目录>` 在独立项目 `toa-demo-data-1816a1740a3ad86581cc` 通过。首次导入 35 秒，两次重置 41.31 秒、40.71 秒。旧 ToA 引导凭证失效，ZhiDeck 应用挂载对应本轮新机构。收尾关闭服务并保留 5 个卷，常驻 5173 HTTP 200。
- `smoke.sh` 在独立项目 `toa-demo-data-ee74aeaf14d41c28ddc2` 通过。Chromium、真实 ToA `23df1ac` 及 ZhiDeck 查询结果一致，使用率 50.0%（1/2），8 条上报去重为 7 条。续保及转化各披露 3 项缺源并显示 N/A。身份激活使用先前的演示适配器。真实 LiteLLM 在隔离栈通过健康检查，指标链路不发起模型调用。遗留为 JA-06 的 08-B 权威快照数值级对账。
- 隔离 Compose 启动、Ruff 0.14.0、Shell 与 Node 语法、JSON 解析、`git diff --check` 均通过。`./scripts/test-postgres.sh` 的迁移升降级、schema 检查及全量 2,413 项通过。Web 容器内 `npx tsc -b && npm run lint && npm run build` 通过，有 10 条既有 lint 警告及 Vite 包体积警告。
- 派单 147 二跑在演示入口、Compose、目标标记适配器及隔离回归测试补齐安全边界。迁移与接口新增均为 0。隔离 Compose 启动、18 项定向回归、Ruff 0.14.0、Shell 与 Node 语法及 `git diff --check` 均通过。`./scripts/test-postgres.sh` 在独立项目通过迁移升降级、schema 检查及全量 2,413 项（0 失败、0 跳过），验证项目普通 `down`。隔离 Web 容器的 tsc、lint、build 通过，保留 10 条既有 lint 警告及 Vite 包体积警告。
- 真实 ToA `23df1ac` 及其 PostgreSQL、ZhiDeck 代理与 Chromium 的三项指标一致。8 条上报去重为 7 条，使用率 50.0%（1/2），续保及转化按预期显示 N/A。隔离 LiteLLM 通过健康检查，指标流程未调用模型。JA-06 的 08-B 权威快照对账继续由 JA-06 跟踪。

## 对外演示讲稿与截图包完成记录

- 交付：[10 分钟讲稿](../demo/toa-metrics/presenter-script.md)、[指标总览（三张指标卡）](../demo/toa-metrics/screenshots/metrics-overview.png)、[指标总览（缺源披露特写）](../demo/toa-metrics/screenshots/metrics-disclosure.png)。在[演示入口](../demo/toa-metrics/README.md)增加材料索引。新增迁移和接口均为 0。
- 实跑：`./docs/demo/toa-metrics/smoke.sh /Users/dev/AI/ToA-Agent-Assistant` 通过。真实 ToA `23df1ac`、ZhiDeck 代理及 Chromium 查询结果一致。导入 1 个机构、1 个团队、2 位代理人和 7 张合成保单。8 条查保单上报去重后为 7 条，使用率 50.0%（1/2）。续保与转化为 N/A，各列出三项缺失来源。两位合成代理人的激活沿用演示身份适配器。隔离 LiteLLM 健康检查通过，本次指标链路无模型调用。
- 演示收尾：`zhideck-toa-metrics-demo` 普通 `docker compose down` 已完成，5 个本轮数据卷均保留。常驻 Web 5173 返回 HTTP 200，7 个常驻容器 ID 前后一致。
- 完成检查：验证项目 `t205-demo-kit-check` 的 `docker compose up -d --wait` 通过。`./scripts/test-postgres.sh` 升迁、schema 检查、降至 base 与再次升迁通过，全量 2,413 项通过，0 失败，0 跳过。Ruff 0.14.0 `check .`、`docker compose exec -T web sh -c "npx tsc -b && npm run lint && npm run build"`、`python3 docs/demo/toa-metrics/test_demo.py`（18 项）及 `git diff --check` 均通过。Web 有 10 条既有 lint 警告和 Vite 包体积警告。验证项目普通 `down`，保留数据卷，随后复核常驻 5173 HTTP 200。
- 遗留：续保与转化的数值级对账继续由 JA-06 跟踪，待 08-B 权威快照接入。

### 缺口 01 · 停用和指标基线回填

- **阶段** 跨仓规格回填，待文档验收。
- **执行者** Codex。
- **日期** 2026-12-13。
- **结论** 分别回填 AC-BC03-3 的控制台与跨仓证据要求、JA-06 合成样例与正式数据要求。
- **记录** 以 ZhiDeck `c42b232` 与 ToA `1fa0607` 为基线。变更限于文档，运行签收继续按各工单执行。[ToA M1 两仓接口与联合验收基线 v1](https://github.com/zhip85/ToA-Agent-Assistant/blob/cd4abbcc571348414623ed67cf68ccf9c8ebe543/docs/tasks/m1-cross-repo-contract.md)。

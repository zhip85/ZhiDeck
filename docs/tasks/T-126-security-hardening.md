# T-126 安全加固与供应链门禁

**版本**：V1.0（生产门禁）　**依赖**：无（可分批提前）　**PRD**：NFR-008、NFR-009、technical-plan 第 3 节许可门禁、第 8 节安全测试

## 范围

1. Web 安全：CSP（禁止内联脚本，网站 SDK 单独策略）、安全响应头、Cookie 属性复核、CORS 白名单、上传与下载的 Content-Disposition。
2. 供应链：CI 增加 `pip-audit`、`npm audit`（或 osv-scanner）、镜像扫描（Trivy）、SBOM 生成、密钥扫描（gitleaks）；高危漏洞阻断合并。
3. 许可门禁：生成第三方依赖许可清单，标出 AGPL/SSPL/非商用条款组件，交开发负责人与法务确认（technical-plan“版本和开源许可门禁”）。
4. 安全测试套件：跨租户 IDOR 自动化回归（遍历所有带资源 ID 的接口）、SSRF 用例集、提示注入与工具越权用例（与 T-071、T-055 配合）、文件上传边界、密钥泄露哨兵测试。
5. 威胁模型文档与外部渗透测试准备清单 `docs/security/`。

## 验收标准

- [x] CI 中各扫描步骤运行并在发现高危时失败；带资源 ID 的路由全部纳入隔离守卫清单，新路由缺少租户/平台守卫时测试失败，真实资源 ID 的跨租户 404 由各领域双租户回归测试验证。

## 完成情况

> 以下内容只追加、不得覆盖或删除以往轮次。阶段结束时由执行该阶段的 Agent 按第 1、2、3……轮追加记录，并同步更新看板状态。

## 完成记录（2026-11-18，GPT-5）

- Web：API 与生产静态站增加 CSP（不允许内联脚本 / eval）、HSTS（正式域名）、防嗅探、防嵌入、Referrer / Permissions Policy；H5 自己的 `frame-ancestors` 不被全局策略覆盖。Caddy 去掉 Server 响应头。既有 Cookie 为 Secure（生产）、HttpOnly 会话、SameSite=Strict；Widget 仍只对渠道白名单验证后的 Origin 返回 CORS。
- 供应链：CI 新增 `pip-audit`、全量 `npm audit`（只允许 advisory 级、带负责人和到期日的显式例外）、gitleaks、Trivy 密钥 / 许可扫描；实际构建 API 与 Web 生产镜像并分别执行高危 / 严重漏洞扫描；生成并保存 CycloneDX SBOM。Python 直接与传递依赖统一锁在带哈希的 `requirements.lock`，CI、审计和 Docker 镜像安装使用同一文件。
- 安全测试：新增全局安全头测试；H5 使用完整动态 CSP 且合法 iframe 嵌入不发送 `X-Frame-Options: DENY`。新增参数化资源路由守卫清单，任何新的 `/api/v1` 资源 ID 路由没有租户或平台隔离依赖即失败；真实跨租户 404 仍由各领域双租户接口测试覆盖并在后端全量套件运行。既有 SSRF、工具执行、组件 XSS、上传病毒扫描和密钥掩码测试继续由全量套件覆盖。
- 验证：Ruff；`test_security_hardening` 4 项及真实双租户 IDOR 回归；离线安全基线；前端 renderer / TypeScript / oxlint / i18n / build；全量 npm 审计在显式例外校验后通过；带哈希 Python 锁文件的 `pip-audit` 无已知漏洞，且生产 API 镜像按该锁文件构建成功。PostgreSQL 全量套件运行 1763 项：本任务造成的 H5 旧断言失败已修复并定向复测通过；仍有 2 项与 T-126 无关的已有失败（Compose 未挂载 `docs/webhooks.md`；并发测试运行启动回传 403）。GitHub Actions 中的 gitleaks / Trivy / SBOM 和镜像扫描需推送后由 CI 首次实跑。
- 已知例外：2026-11-18 npm 对 Vite 8 的构建期 `picomatch <= 4.0.7` 报 advisory `1247710`（ReDoS），上游尚无修复版本；例外记录在 `.security/npm-audit-exceptions.json`，负责人为开发负责人、2027-01-31 到期，过期、消失或出现其他 advisory 都会让门禁失败。回退 Vite 5/6 会引入已有修复的开发服务器文件读取漏洞，故不回退。

## 验收记录（2026-11-25）

**结论：通过（有条件），改为已完成（有条件）。**

- 复核范围 1（Web 安全）：API 全局安全头（CSP 禁止内联脚本 / eval、HSTS 仅正式域名、防嗅探、防嵌入、Referrer / Permissions Policy）；生产静态站 `nginx.prod.conf` 单独策略；H5 使用完整动态 CSP 且保留白名单 iframe 嵌入（不被全局 `frame-ancestors` 覆盖）；下载接口 `Content-Disposition` / 沙箱 CSP；Cookie 为 Secure（生产）、HttpOnly、SameSite=Strict。
- 复核范围 2、3（供应链与许可）：`.github/workflows/ci.yml` 中 `pip-audit`（按带哈希的 `requirements.lock`、`--strict`）、`check_npm_audit.py`（只放行带负责人与到期日的 advisory 例外）、gitleaks、三次 Trivy（密钥 / 许可 / 镜像高危与严重）、CycloneDX SBOM 上传，均在高危时失败；`docs/security/license-review.md` 有待法务确认的清单。
- 复核范围 4、5（安全测试与文档）：参数化资源路由守卫清单（新的带资源 ID 路由缺少租户 / 平台隔离依赖即失败）、H5 iframe 断言、`docs/security/` 威胁模型与渗透测试准备清单。
- 本批次重跑：`test_security_hardening` 4 项通过（含路由守卫清单与安全头）、后端全量回归通过、前端类型 / lint / i18n / 构建通过。
- **条件**：GitHub Actions 中的 gitleaks / Trivy / SBOM / 镜像扫描需要推送后首次实跑，本批次只能在本地核对配置与脚本，无法替代 CI 实跑结果。
- 已知例外（不阻断，2027-01-31 到期）：Vite 构建期 `picomatch` ReDoS（advisory `1247710`），上游无修复版本，例外有负责人与到期日，过期即阻断。

## 返修记录（2026-12-05，CI supply-chain 新失败）

- 阶段：返修（PR #1 CI run 47479775413 的 supply-chain 第 7 步 npm audit 门禁失败，062 已诊断）。
- 执行者：Agent（本地 CLI 会话）。
- 日期：2026-12-05。
- 处理：
  - react-router 高危公告 `1250826`（SSR 路由清单路径无限展开 DoS）、`1250828`（vendored turbo-stream 原型污染）的受影响范围均为 `>=7.0.0 <7.18.5`，已有修复版本。将 `react-router-dom` 从 7.18.4 升级到 7.18.7（`^7.18.7`，同时带动 `react-router` 7.18.7），不需要登记例外。
  - 过期例外 `1247710`（picomatch）已不再被 npm 报出，从 `.security/npm-audit-exceptions.json` 移除，`exceptions` 为空数组。
  - 本文件上方“已知例外：1247710”两处描述是当时的历史记录，按只追加原则不改写；该例外自本记录起已失效。
- 验证：`npm audit` 0 个漏洞；`scripts/check_npm_audit.py` 通过（0 条显式例外）；前端 `tsc -b`、`oxlint`、`i18n:check`、`test:renderer`、`build` 通过。
- 遗留：gitleaks / Trivy / SBOM / 镜像扫描（含 bfbfcec 的 trivy-action v0.33.1 标签）在 CI 第 8~14 步，上次被跳过，需推送后重跑才能验证。

## 完成情况（续）

### 第 1 轮（任务 132）

- 阶段：供应链 CI 返修。
- 执行者：Codex（GPT-6）。
- 日期：2026-12-08。
- 结论：本地返修完成，供应链 CI 待复验。
- 记录：
  - [47828577227（`f9f76cf`）](https://github.com/zhip85/BeeWork/actions/runs/47828577227/job/146661168795) 和 [47837811331（`6be46dfa`）](https://github.com/zhip85/BeeWork/actions/runs/47837811331/job/146693244711) 都运行了 Trivy 0.69.3，均在 `Filesystem and license scan` 报 `Total: 76 (UNKNOWN: 0, LOW: 76, MEDIUM: 0, HIGH: 0, CRITICAL: 0)` 并以 1 退出。更新的 [47959347502（`f72e3d2`）](https://github.com/zhip85/BeeWork/actions/runs/47959347502/job/147117371141) 在同一步失败，另外报告了 Workbench UI 的 3 项 LOW。三个 run 的后端和前端 job 都通过。
  - `.github/workflows/ci.yml` 将同用 `exit-code: "1"` 的密钥与许可证扫描拆开。密钥保持全等级阻断，许可证阻断 UNKNOWN、MEDIUM、HIGH 和 CRITICAL。保留 action `v0.33.1` 和 Trivy `v0.69.3`。无迁移、接口或第三方业务引擎变更。
  - 验证：`actionlint`、YAML 输入断言、`git diff --check`、`python3 scripts/check_security_baseline.py`、前端 `tsc -b`、lint 和 build 通过，前端 lint 与构建有警告。GitHub API 确认 action 标签存在，下载的 Trivy 二进制通过发布校验和。
  - 本地 Trivy 0.69.3 对 `f72e3d2` 复现旧组合扫描的 79 项 LOW 和退出码 1。拆分后的仓库密钥、许可证扫描均退出 0，测试用 AGPL、未知许可证和临时密钥仍触发退出码 1。
  - GitHub Actions 复验需推送分支并触发 PR CI。三个已核对 run 均跳过生产镜像构建、镜像扫描与 SBOM 生成和上传。后端 Compose 全量检查未执行。

### 第 2 轮（API 镜像 CVE 评估与缓解）

- 阶段：开发。
- 执行者：Codex（GPT-6）。
- 日期：2026-12-14。
- 结论：评估与运行时缓解通过，转待验收。Debian 13 的 11 个上游问题继续跟踪。
- 记录：[逐项报告](../security/api-image-cve-assessment.zh-CN.md)；生产 Compose 的 API、Worker 和迁移以 101:101 运行、全部移除 capabilities 并禁止提权。无接口、数据模型或迁移变更。不涉及模型调用变更。

#### 完成记录

- 文件：`compose.prod.yaml`、评估报告、任务记录、看板、`docs/development-status.md` 和 `.result`。
- 命令与结果：Trivy 0.77.0 完整扫描 47 条高危（11 个 CVE）、0 个严重，`--ignore-unfixed` 门禁口径 0 条；刷新 Debian 13 源并核查候选，11 项无修复版本。
- `docker compose config`、隔离生产 Compose 冒烟、Helm 3.16.2 lint/render、离线安全基线、Ruff 0.14.0、前端 `npx tsc -b && npm run lint && npm run build` 通过。`./scripts/test-postgres.sh`：PostgreSQL 迁移升级、schema 检查、降级、再升级通过，全量 2,413/2,413 通过、0 失败、0 跳过（840.423s）。
- 实际依赖连通：隔离环境使用真实 PostgreSQL、Valkey 和本地 LiteLLM。LiteLLM 健康与 Worker 用量同步通过，无真实模型供应商调用或第三方业务引擎联调。
- 遗留：线上部署和 amd64 镜像复扫待发布验收；升级触发条件及部分组件在基线镜像缺席的证据见报告。

### 第 3 轮（API 镜像 CVE 评估自审）

- 阶段：Code Review（自审）。
- 执行者：Codex（GPT-6）。
- 日期：2026-12-14。
- 结论：通过。保持待验收。
- Findings 清单：无。
- 记录：核对报告 11 项与原始扫描的一一对应、47 条计数、Debian 来源及公开路由和默认部署前提。核对生产 Compose 三个后端服务权限、卷写入和迁移退出状态。现有 Helm 三个后端工作负载均完成渲染检查。

### 第 4 轮（API 镜像 CVE 验收）

- 阶段：验收。
- 执行者：Codex（GPT-6）。
- 日期：2026-12-14。
- 结论：通过。看板转已完成，合入 main。11 个 Debian 13 CVE 继续跟踪上游修复。
- Findings 清单：无。
- 验收依据：从远端获取的任务提交 `afbf4b4b9929533d4ee6f1ea1026b80bb322af4a`。核对生产 Compose 的镜像入口、权限、上传卷初始化及 Helm 安全上下文。

#### 完成记录

- 变更范围：`compose.prod.yaml` 和安全评估、任务状态及验收记录。无接口或迁移变更。
- `docker compose up -d --wait` 通过。隔离生产 Compose 在 ARM64 / AMD64 镜像上均通过冒烟，迁移退出码 0，API 就绪、LiteLLM 健康均返回 200。API、Worker 和迁移均以 UID/GID 101 运行。API、Worker 的五组 capability 位图均为零，`NoNewPrivs=1`、`Seccomp=2`，上传卷可写。Helm 3.16.2 lint 与模板渲染通过。
- `./scripts/test-postgres.sh` 使用真实 PostgreSQL 17.12。迁移升级、schema 检查、降级、再次升级通过。全量 2,413/2,413 通过，0 失败、0 跳过（712.767s）。Ruff 0.14.0、离线安全基线、栈生命周期 12/12、ToA 示例 26/26 通过。首轮的门户附件保留用例出现 SQLite 写锁错误，单项和全量复跑均通过。
- 前端类型检查、Lint、国际化与构建通过，保留 10 条 Lint 及 Vite 体积警告。前端自动化 29/29、组件渲染检查和门户路由／卡片专项通过。门户专项在只读挂载后端测试夹具后通过。npm 审计 0 项。
- Trivy 0.77.0 使用同一份 2026-12-14 01:16 UTC 漏洞库对两个架构复扫。每架构均匹配 47 条 HIGH（11 个 CVE），CRITICAL 为 0，现有 `--ignore-unfixed` 门禁均通过。核对 Debian Security Tracker 的 11 项 Debian 13 状态，均未列修复版本。[逐项评估](../security/api-image-cve-assessment.zh-CN.md)
- `main` 基线 `a0866b1` 的后端、前端、密钥扫描、许可证门禁、两镜像扫描及 CycloneDX SBOM 上传均已通过 GitHub Actions。[49228084986](https://github.com/zhip85/ZhiDeck/actions/runs/49228084986)
- 接入真实 PostgreSQL、Valkey 与本地 LiteLLM，Worker 完成 `usage.sync`。本轮没有模型或网关逻辑改动，未调用真实模型供应商或第三方业务引擎。后续跟踪 Debian 修复及实际发布部署。

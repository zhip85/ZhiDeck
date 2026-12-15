# B-rest-1 ZhiDeck 标识改名第一批

以前端包名、Tauri 应用身份与 crate、Docker 镜像名、Helm chart、指标与日志前缀、Webhook 请求头及 Widget 全局名为范围。依据为改名清单 B-2 至 B-9 和本轮执行单。以新仓 `origin/main` 为基线。Webhook 与 Widget 保留旧名作为弃用别名。

验收包括 PostgreSQL 迁移及后端全量回归、前端构建、相关标识与兼容检查，以及常驻 5173 的 HTTP 200。隔离 Compose 项目使用无 `-v` 的 `down` 收尾。

## 改动范围

- npm 包与锁文件使用 `zhideck-web`、`zhideck-workbench-ui`。Tauri 的 productName 与窗口标题使用 ZhiDeck Workbench，bundle identifier 使用 `dev.zhideck.workbench`，crate、lib 与入口同步更新。已有桌面安装会识别为新应用，签名身份和 Tauri 管理的应用数据目录会随 bundle identifier 改变。
- Compose 的 Web 开发与生产镜像、CI 扫描镜像、WAL-G 演练镜像和 API 默认镜像改用 `zhideck-` 前缀。Helm chart 使用 `deploy/helm/zhideck/` 和 `zhideck.*` helpers，并更新 GHCR 镜像路径、Secret、TLS Secret、Vault Transit Key 的默认值。已有 release 的覆盖值见部署文档。
- API 与 Worker 的 12 个指标族、Prometheus 抓取 job、SLO 记录与告警，以及 Grafana 查询同步改名。Grafana Dashboard 和数据源 UID 沿用已有值，保证现存数据卷可以更新仪表盘并继续使用已有链接。日志上下文、日志 handler 标记和评测追踪元数据字段使用 ZhiDeck 前缀。
- Webhook 发送四个 `X-ZhiDeck-*` 请求头及等值的 `X-BeeWork-*` 弃用别名，文档和中英文设置页使用新名。Widget 提供 `window.ZhiDeckWidget`、`data-zhideck-widget` 及弃用别名。同一页面重复加载或混合加载旧缓存脚本时复用原有实例。

## 完成情况

### 第 1 轮

- 阶段：开发
- 执行者：Codex / GPT-6
- 日期：2026-12-11
- 结论：通过，进入自审。
- 记录：改名和兼容别名已实现。PostgreSQL 迁移、后端全量、前端构建、Workbench Rust 测试及隔离环境端到端检查通过。

### 第 2 轮

- 阶段：Code Review（自审）
- 执行者：Codex / GPT-6
- 日期：2026-12-11
- 结论：通过，转待验收。
- Findings：无。
- 记录：复核 Header 同值和验签、Widget 重复加载与旧缓存兼容、Helm 升级资源身份及 Grafana 已有数据卷更新。发布环境镜像拉取待确认。

## 完成记录

- 基线为 `origin/main` 的 `85f04f3`。变更覆盖前端与 Workbench 包配置、Tauri、Compose、CI 镜像扫描、备份演练、Helm、监控配置、后端日志及评测元数据、Webhook 文档与字典、Widget 及回归脚本。数据库迁移 0，新 API 路由 0。
- Ruff 0.14.0 通过。`./scripts/test-postgres.sh` 的升级、schema 检查、降级到 base 和再次升级全部通过。后端全量 2,381 项通过，0 失败，0 跳过。年度概览 / 报表 P95 为 72.0 / 44.1 ms。
- Web 的 tsc、lint、生产构建、i18n（31 个命名空间）及 renderer 检查通过。lint 有 10 条 warning，Vite 有体积 warning。补充 `style:check` 在基线与任务分支均报相同 5 处 `App.css` 字号令牌问题。本次界面检查覆盖双语字典、Web 入口和 Widget/H5 行为。Webhook 设置页的多视口目视检查及原生 H5 移动端浏览器检查留待验收。
- Workbench UI 构建通过。`cargo test --locked --offline` 通过 29 项，0 失败，1 项既有设备 mTLS E2E 被标记为忽略。桌面签名和打包安装待验证。
- 开发及生产 Compose 配置通过，开发和生产 Web 镜像均成功构建。Helm 1 个 chart lint 通过，渲染 15 个资源，旧 release 覆盖配置保留 15 个资源名和 9 个 selector。Promtool 校验 19 条规则通过。API 与 Worker 实测 12 个新指标族。Grafana 使用已有数据卷更新查询，原 Dashboard / 数据源入口均返回 200。
- 隔离 LiteLLM 网关 E2E 21 项、Open API / H5 E2E 42 项、运行中的 Widget 9 项检查全部通过，另有 H5 和组件渲染两套 jsdom 检查通过。对真实 LiteLLM 验证了同步、鉴权和访问控制，模型回复由 `mock_response` 提供。Open API 测试按单条 CSP 指令检查 H5 嵌入限制。
- 隔离 Compose 项目以普通 `docker compose down` 停止，保留测试卷。常驻 `http://localhost:5173/` 在收尾后返回 HTTP 200。
- 遗留：三份 GHCR 默认标签的镜像清单查询均返回 `denied`，生产部署需确认镜像发布或设置已有镜像路径。清单外残留包括数据库与环境变量名、浏览器状态键、Workbench 设备密钥的现有目录和 AAD、Webhook User-Agent、历史迁移和文档、生产域名和邮件落款、LiteLLM team 名称及 Langfuse 评测数据集标识。

### 第 3 轮

- 阶段：异构验收 115
- 执行者：GitHub Copilot CLI / mai-code-2-flash（只读评审）；Codex / GPT-6 记录
- 日期：2026-12-12
- 结论：通过。高危 0 项，转已完成。
- Findings：无。
- 记录：在 `8de42e3` 静态核查第一批改名范围、Webhook 四组新旧头字段等值及签名兼容、Widget 新旧脚本两种加载顺序、Grafana Dashboard 和数据源原 UID、CI / Compose / Helm 镜像命名和既有 Helm release 的升级配置。GHCR 默认标签的实际拉取、桌面签名和打包安装、真实移动浏览器行为本轮未验证。未运行写状态的测试或连接第三方引擎。

## 异构验收 115 的 GHCR 跟进

三份 Helm 默认镜像均使用 `ghcr.io/zhip85/zhideck-{api,worker,web}:0.1.0`。以合入验收记录的远端 `main`（`c7f36da`）为基线。三个 manifest 查询均返回 `denied`，匿名 GHCR token 请求均返回 403。仓库仅有 CI，成功运行 48816888420 的供应链作业构建并扫描本地镜像，没有 GHCR 登录或推送步骤。Actions 的默认 token 权限为 read。GitHub GraphQL 的旧 DOCKER 包查询返回 0，此接口已弃用。当前 GHCR 包列表查询因 CLI 凭据缺少 `read:packages` 返回 403，按包名查询均返回 404。现有证据确认了仓库发布路径缺失，三个包是否已由其他途径创建、是否含 `0.1.0`、可见性和关联仍待包管理员确认。[CI 运行记录](https://github.com/zhip85/ZhiDeck/actions/runs/48816888420)

新增独立的 `Publish Helm images` workflow。合入后只能从本仓库的 `main` 手动运行，发布作业用 `GITHUB_TOKEN` 和作业级 `packages: write`。镜像地址和标签取自 chart，API 和 Worker 共用一次后端构建，Web 使用生产 Dockerfile。OCI 标签记录来源仓库与提交；推送后检查三个 manifest。部署文档补充了发布入口及私有包的 `global.imagePullSecrets` 配置。无迁移、应用接口和第三方引擎接入变更。

### 待 Leo 操作

1. 打开 [zhip85 的 Packages](https://github.com/zhip85?tab=packages)，分别查找 `zhideck-api`、`zhideck-worker` 和 `zhideck-web`，查看包可见性、来源仓库和版本列表中的 `0.1.0`。对已有包，若来源仓库为空，在包详情的版本下方用 **Connect repository** 选择 `zhip85/ZhiDeck`。若来源已指向其他仓库，先确认归属再调整。若本仓库尚无发布权限，在 **Package settings → Manage Actions access → Add repository** 选择 `zhip85/ZhiDeck` 并给 **Write** 权限。[关联仓库](https://docs.github.com/en/packages/learn-github-packages/connecting-a-repository-to-a-package) · [包权限](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility)
2. 任务分支审查并合入后，在目标提交 CI 通过时进入 **Actions → Publish Helm images → Run workflow → main**。缺少的包会在成功推送时创建，首次发布默认为私有。已有 `0.1.0` 时先核对来源和 digest，再决定是否复用该标签。[GHCR 发布与可见性](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)
3. 仅在确认镜像获准对外发布，并且部署需要匿名拉取时，在每个包的 **Package settings → Danger Zone → Change visibility** 选择 **Public**，输入包名确认。公开后无法切回私有。私有包若已独立管理权限，可在 **Package settings → Manage access → Invite teams or people** 给部署凭据对应的账号 **Read** 权限。私有部署通过目标命名空间的 registry pull Secret 和 Helm `global.imagePullSecrets` 使用该凭据。按最终访问方式复验三个 `0.1.0` manifest。[可见性设置](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility#configuring-visibility-of-packages-for-your-personal-account)

### 第 4 轮

- 阶段：115 GHCR 跟进开发
- 执行者：Codex / GPT-6
- 日期：2026-12-12
- 结论：仓库改动及本地完成检查通过，转待验收。GHCR 首次发布和实际拉取待复验。
- 记录：发布 workflow 和部署说明已推送到 `task/ghcr-default-images`。三个目标包的当前可见性和关联状态待 Leo 核对，GitHub 包设置没有改动。

### 第 5 轮

- 阶段：Code Review（自审）
- 执行者：Codex / GPT-6
- 日期：2026-12-12
- 结论：通过，维持待验收。
- Findings：无。
- 记录：复核发布作业只可从本仓库 `main` 手动触发、仅发布作业申请 packages 写权限、三份推送引用与 chart 渲染匹配，以及私有拉取配置覆盖 API、Worker、Web 和迁移 Job。首次发布依赖任务分支合入和现有包授权。

### GHCR 完成记录

- 改动文件为 `.github/workflows/publish-images.yml`、`docs/ops/deploy.md`、本任务规格、任务看板和开发进度。无数据库迁移或应用接口变更。隔离 Compose 启动了本地 LiteLLM，未调用真实第三方引擎或模型供应商。
- `actionlint .github/workflows/publish-images.yml`、`helm lint deploy/helm/zhideck` 和 `git diff --check` 通过。执行 workflow 的镜像读取步骤，输出精确匹配 `helm template` 的三份唯一镜像引用，非预期命名空间被拒绝。带 `global.imagePullSecrets` 渲染时，三个 Deployment 和迁移 Job 均引用指定 Secret。
- 隔离 `docker compose up -d` 通过，Ruff 0.14.0 `check .` 通过。 `./scripts/test-postgres.sh` 通过完整迁移升降级、schema 检查及 2,386 项测试。Web 容器中的 `npx tsc -b && npm run lint && npm run build` 通过，保留 lint 及 Vite 警告。隔离 Compose 已停止，保留其卷。
- 遗留为 GHCR 包可见性和关联的仓库端复核、新 workflow 的首次镜像推送，以及以实际部署身份拉取三个默认标签。

### 第 6 轮

- 阶段：121 异构验收
- 执行者：GitHub Copilot CLI / mai-code-2-flash（独立评审），Codex / GPT-6（复核）
- 日期：2026-12-12
- 结论：通过，高危 0 项。代码验收完成，GHCR 首次发布与实际拉取待复验。
- Findings：
  - 121-01（低），`deploy/helm/zhideck/values.yaml`、`.github/workflows/publish-images.yml`。重复发布不同提交可覆盖同一标签。既有 Helm 部署重新拉取时可能取得新 digest。部署文档要求新版本先更新 chart 标签。
  - 121-02（低），`.github/workflows/publish-images.yml`。构建与推送共用 runner，若构建能篡改宿主发布环境，会影响后续推送。当前凭据只在推送步骤注入，checkout 关闭凭据持久化。
- 记录：以远端任务分支 `3f3c878` 为验收依据。静态复核仅允许仓库 `zhip85/ZhiDeck` 的 `main` 手动运行发布作业，作业权限为 `contents: read`、`packages: write`。镜像读取脚本在本地输出与 Helm 默认值一致的三份 `0.1.0` 引用，并拒绝错误命名空间和含换行的标签。复核三个 Deployment 和迁移 Job 的镜像引用、生产 Dockerfile 入口、推送后的 manifest 检查；`git diff --check` 通过。本轮未执行发布。待 Leo 确认包授权并手动发布，随后用部署身份复验拉取。

### 第 7 轮

- 阶段：GHCR 发布返修
- 执行者：Codex / GPT-6
- 日期：2026-12-15
- 结论：已为镜像推送添加有限重试，待从 main 复验真实发布。
- 记录：[首次发布](https://github.com/zhip85/ZhiDeck/actions/runs/49557206032/attempts/1) 的作业令牌获得了 `Packages: write`，GHCR 登录成功，API 镜像上传层后返回 `denied`。[原作业重跑](https://github.com/zhip85/ZhiDeck/actions/runs/49557206032/attempts/2) 成功推送 API 和 Worker，Web 上传层后返回同一错误。workflow 对每份已构建镜像最多推送三次，依次等待 5 秒和 15 秒，推送全部成功后读取三个 manifest。GHCR 返回的日志没有提供拒绝 manifest 的具体原因。
- 完成记录：改动 `.github/workflows/publish-images.yml`、本任务规格、任务看板和开发进度。无迁移或应用接口变更。隔离 Compose 启动本地 LiteLLM，未调用真实第三方引擎。`actionlint`、`git diff --check`、Helm 默认镜像读取、推送脚本的临时失败恢复/持续失败/登录失败检查均通过。隔离 `docker compose up -d`、Ruff 0.14.0、`./scripts/test-postgres.sh`（迁移与 2,420 项测试）以及 Web 容器的类型检查、lint 和 build 通过。

### 第 8 轮

- 阶段：Code Review（自审）
- 执行者：Codex / GPT-6
- 日期：2026-12-15
- 结论：通过，转待复验。
- Findings：无新增。
- 记录：作业继续使用工作流令牌和作业级 `packages: write`。重试复用同一镜像，重试耗尽会使发布失败，三个 manifest 仅在全部推送成功后验证。保留第 6 轮已有 findings。

### 第 9 轮

- 阶段：GHCR 发布复验
- 执行者：Codex / GPT-6
- 日期：2026-12-15
- 结论：发布复验通过。三个 Helm 默认标签已发布，实际部署身份的拉取待验收。
- 记录：[Publish Helm images #2](https://github.com/zhip85/ZhiDeck/actions/runs/49561861454) 从 `main` 的 `5251796` 构建并推送三个 `0.1.0` 镜像。首次推送均成功，`docker buildx imagetools inspect` 回读的 digest 与推送结果逐一匹配，三个清单均含 `linux/amd64`。
- API 与 Worker digest 为 `sha256:6a29f3810e2aa571c5a64db998b55603d01922b0cb3be65ca72043160041c15c`，Web digest 为 `sha256:1b31f3c5639e77144b3095766c7de121a55752351a9fa6a59389d0895d1ab795`。
- 复核结果：发布作业没有新增问题。第 6 轮的 121-01 与 121-02 为既有低风险跟踪项。本轮回读使用发布作业的 `GITHUB_TOKEN`。初次 manifest 请求遭拒的具体原因仍未确认。

# T-209 测试栈残留防复发

## 目标与范围

2026-12-12 磁盘事件中，12 套以上测试构建占用约 7.5 GB。为仓库内启动一次性隔离栈的演示和联验入口增加统一的磁盘预检和退出清理。此任务无需前置交付，无产品 PRD 变更。

## 验收标准

- 启动前以 `df` 检查可用空间，低于 15 GiB 或无法确认空间时明确报错并退出。
- 一次性栈在成功、失败和可捕获中断时清理，临时目录名称带日期，退出时删除本轮临时产物。
- 交互演示仍可手动关闭并重置。常驻 5173 复核 HTTP 200。
- 记录机制和自动化测试结果，提交并推送任务分支。

存量资源清理、全局 Docker prune、业务与模型网关行为变更超出本次范围。

## 完成记录

- 脚本：`scripts/test-stack-lib.sh` 提供统一预检与日期前缀目录。ToA 冒烟、`scripts/check_prod_compose.sh`、T-184 `run-gate.sh` 在退出时关闭本轮栈并释放临时产物。失败的 ToA 首次导入也清理。ToA 交互演示状态保存于 `.local/toa-demo`，沿用 `down/reset`。
- 文档与 CI：`docs/ops/test-stacks.md` 记录预检、退出、回收边界与复核命令。部署、ToA、T-184 手册更新入口。CI 后端作业加入两个生命周期测试入口。
- 专项：`python3 scripts/test_stack_lifecycle.py` 11 项通过，`python3 docs/demo/toa-metrics/test_demo.py` 23 项通过。覆盖门槛两侧及等值、第二文件系统、df 失败、部分启动后清理、TERM、关闭失败和证据导出。Shell 语法、三个 Compose 配置及 actionlint 通过。
- 真实环境：约 11.4 GiB 可用时，三个一次性入口全部返回 1 并报告最低需要 15 GiB。Compose 列表只剩常驻项目，5173 HTTP 200。启动后的新隔离栈收尾由命令替身验证。
- 完成检查：`docker compose up -d`、Ruff 0.14.0（使用同版本现有二进制）、`TEST_DB_NAME=beework_t209_test ./scripts/test-postgres.sh` 的迁移、schema 检查和 **2,413 项全量测试（0 失败、0 跳过）**、Web tsc／lint／build 均通过。Web Lint 有 10 条既有警告，构建有既有大 bundle 提示。本轮测试库已删除。
- 迁移、接口与真实第三方引擎：均无新增。未进行模型或网关联验。Docker Desktop VM 配额和 BuildKit 缓存继续由 Docker 管理。

## 完成情况

### 第 1 轮

- 阶段：开发
- 执行者：Codex / GPT-6
- 日期：2026-12-12
- 结论：开发及验证通过，进入自审
- 记录：专项 34 项及 PostgreSQL 全量 2,413 项通过，三入口真实低水位拒启。验证细节见完成记录。

### 第 2 轮

- 阶段：Code Review（自审）
- 执行者：Codex / GPT-6
- 日期：2026-12-12
- 结论：通过，待验收
- Findings：
  - 无
- 记录：核对预检先于 Compose 启动、收尾使用本轮项目、常驻项目保护及 ToA 关闭命令在低水位下仍可执行。

### 第 3 轮

- 阶段：异构验收
- 执行者：Codex / GPT-6，GitHub Copilot CLI / mai-code-2-flash
- 日期：2026-12-12
- 结论：不通过，转返修中
- Findings：
  - F-01（高）`docs/demo/toa-metrics/demo.sh:10,184–191,253–259,271–278`，`compose.yaml:40–41,115–116`。交互演示执行 `seed → down` 后，保留的演示依赖本地镜像。后续 `smoke` 与其共用 Compose 项目名，归属检查只检查容器、网络和本轮命名卷。冒烟退出的 `down --rmi local` 会按项目清理 API / Worker 共用镜像，Compose 5.7.1 还会按项目与服务标签选中前一轮构建的镜像。旧演示的 `reset` 在镜像检查时失败。
  - F-02（中）`scripts/check_prod_compose.sh:8–12`，`docs/qa/t184-2026-11-29/run-gate.sh:8–12`，`docs/demo/toa-metrics/demo.sh:92–100`。Docker 数据根目录无法从宿主机访问时，三个入口都会跳过对应的 `df` 检查。Docker Desktop 或其他独立 Docker 数据文件系统可能低于门槛，而已检查的宿主机路径仍有足够空间，导致无法确认 Docker 实际写入位置的余量时仍可起栈。运维文档已披露 VM 配额限制，脚本仍未对此条件拒启。
- 记录：验收提交 `2e68431`。Copilot CLI 返回 FAIL。Copilot 提出的交互式 reset 遇到卷删除失败后可能保留卷，属于交互演示保留数据边界，未作为一次性栈清理缺陷。已检查的路径按 15,728,640 KiB 执行比较，等于门槛允许启动，`df` 失败或解析失败时拒启。宿主机可用约 10.6 GiB，本轮仅做只读检查，Shell 语法与 `git diff --check` 通过，常驻 5173 返回 HTTP 200。

### 第 4 轮

- 阶段：返修
- 执行者：Codex / GPT-6
- 日期：2026-12-12
- 结论：F-01、F-02 已修复，转待复验。
- F-01（已修复）：`docs/demo/toa-metrics/demo.sh` 和 `compose.yaml` 为冒烟分配独立 Compose 项目，并仅移除本轮四个构建标签。新交互演示也使用本轮镜像标签，已有七行状态文件继续使用原有 API/Worker 镜像。回归用例覆盖关闭后冒烟再重置旧、新格式的演示。
- F-02（已修复）：`scripts/test-stack-lib.sh` 统一确认本机 Docker 数据根目录并执行 `df`。`scripts/check_prod_compose.sh`、T-184 `run-gate.sh` 和 ToA 启动入口均在 Compose 前检查。Docker Desktop、远程引擎、不可测或低水位的数据目录拒启。ToA `down` 可在低水位下执行。
- 完成记录：更新运维和 ToA 手册。生命周期 12 项、ToA 26 项、Shell 语法、三个 Compose 配置和 `git diff --check` 均通过。实际可用约 11.4 GiB，三个入口均返回 1 并提示至少 15 GiB，Compose 只列出常驻项目，5173 HTTP 200。本轮按磁盘限制未启动真实隔离栈，启动后清理由替身回归覆盖。无接口、迁移、第三方引擎变更，本轮未重跑首轮的 PostgreSQL 全量和网关联验。

### 第 5 轮

- 阶段：异构复验
- 执行者：Codex / GPT-6，GitHub Copilot CLI / mai-code-2-flash
- 日期：2026-12-12
- 结论：通过（`VERDICT: PASS`），转已完成。
- F-01（复验已修复）：一次性 Compose 项目与四个构建标签均按运行隔离。七行旧状态及八行新状态均可在冒烟收尾后重置。
- F-02（复验已修复）：三个入口均拒绝数据目录不可确认的 Docker 环境及低水位，ToA `down` 保持可用。
- 新 Findings：无。
- 记录：复验对象为任务分支已推送提交 `c0eab6e94ac685ddc658c9837d788640192344d6`。Copilot CLI 审查返修 diff 和回归记录。本轮可用空间低于 15 GiB，未启动真实隔离栈。

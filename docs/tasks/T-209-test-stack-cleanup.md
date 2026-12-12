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

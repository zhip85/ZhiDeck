# T-212 ZhiDeck 文档、场景包模板与性能基线

直接派单 316，汇总原派单 301、304、308。无业务实现前置依赖。

## 范围与验收

- README、生产部署与场景包开发指南提供中英双语入口，并与仓库当前实现对齐。
- 提供可复制的场景包模板、完整合成示例及离线校验脚本，验证有效文件和无效文件。模板依据 [Workbench / 门户 / 控制台 PLAN](./PLAN-beework-workbench-portal-console.md) 第一节、3.5 和 BC-05，用于交付评审。
- 提供可重跑的本地性能基线与慢查询清单，记录负载、数据规模、延迟分位数、失败数、环境与 SQL 测量边界。参考原 PRD NFR-002 和 [T-125](./T-125-performance-capacity.md)。

## 不在范围

场景包导入与运行接口、上架及灰度实现、生产容量门禁与性能优化、供应商模型端到端压测。

## 完成情况

### 第 1 轮

- 阶段：开发
- 执行者：Codex / GPT-6
- 日期：2026-12-14
- 结论：通过，转待验收。
- 记录：双语 README、部署与场景包指南交付。模板和报销制度示例可校验。控制台性能基线使用真实 PostgreSQL 和合成数据，完成两轮测量，详见完成记录。

### 第 2 轮

- 阶段：Code Review（自审）
- 执行者：Codex / GPT-6
- 日期：2026-12-14
- 结论：通过，保持待验收。
- Findings：无本轮交付缺陷。现有 Helm chart 首装 hook 的资源依赖已在中英部署文档和下方遗留问题记录。

### 第 3 轮

- 阶段：验收
- 执行者：Codex / GPT-6
- 日期：2026-12-14
- 结论：通过，转已完成。
- 记录：合并候选树的 PostgreSQL 迁移升级、schema 检查、降级、再升级均通过。后端全量 2,413/2,413 通过，0 失败、0 跳过。Ruff 0.14.0、Web 类型检查、Lint、国际化与构建通过。双语入口的 67 个相对链接有效，2 个场景包有效，7 个无效输入按预期拒绝。独立复跑性能基线，720/720 计时请求成功，120 次预热无失败。生产 Compose 配置解析、Helm lint 和模板渲染通过。真实 Kubernetes 首装与生产容量仍待目标环境验证。未涉及模型、网关或第三方业务引擎联调。
- Findings：无本轮交付缺陷。Helm 迁移 hook 的首装前置条件已记录在部署文档中。

## 完成记录

- 文档：`README.md`、`README.zh-CN.md`、`docs/ops/deploy.md`、`docs/ops/deploy.zh-CN.md`、`docs/scene-pack-guide.md`、`docs/scene-pack-guide.zh-CN.md`、`docs/ops/performance.md`。
- 模板及示例：`examples/scene-packs/template/{manifest.json,prompt.md}`、`examples/scene-packs/expense-policy/{manifest.json,prompt.md}`。校验器为 `scripts/validate_scene_pack.py`，2 个有效包通过，7 个无效输入被拒绝。
- 复跑：`./scripts/benchmark_control_plane.sh` 使用 `scripts/benchmark_control_plane.py`。两轮、每轮 3 个接口各以 1/5 并发运行，720/720 个计时请求成功，另有 120 次预热无失败。5 并发 P95（ms）：列表 162.87/163.29、概览 167.47/163.36、报表 125.31/124.64。真实 PostgreSQL 17.12，未连接模型供应商、知识引擎和追踪服务。
- 验证：`docker compose up -d --no-recreate` 通过，7 个常驻服务运行。Ruff 0.14.0 检查后端和新增脚本通过。`TEST_DB_NAME=zhideck_t212_regression ./scripts/test-postgres.sh` 通过迁移升级、`alembic check`、降级、再升级及后端全量 2,413 项（0 失败，0 跳过）。Web 的 `tsc -b`、`npm run lint`（10 条既有警告）、`npm run build` 通过。生产 Compose 配置解析、Helm 3.17.3 lint／render（584 行）、67 个本地文档链接、Shell 语法和 Git 空白检查通过。清理本轮临时数据库后，常驻 Web 返回 HTTP 200。
- 迁移、业务接口新增均为 0。未涉及模型／网关变更。场景模板为离线交付，运行与上架状态见 WB-06／BC-05。
- 遗留：Helm 首装迁移 hook 依赖预先存在的 ConfigMap 和 ServiceAccount，目标集群仍待验证。生产域名证书及正式生产能力验收见部署指南和 T-125。

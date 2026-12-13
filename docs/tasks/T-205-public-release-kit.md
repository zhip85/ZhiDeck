# T-205 / 发布材料预备包

直接派单 ②。以 [T-205 指标闭环演示](./T-205-bc-partner-ops-org.md#指标闭环演示)和 152 截图包为材料来源。

## 范围与验收标准

- 更新日志与首个 Release notes 草稿均提供中英文，覆盖功能、ToA 指标闭环和三种部署方式。
- 两份 README 都嵌入 152 的总览和披露截图，解释三项指标、零值和 N/A。
- 官网更新脚本使用 `zhip85/ZhiDeck`，默认预览，显式应用前验证匿名访问。交付到任务分支供验收，官网应用留待仓库公开后。
- 本单交付文档、静态图片和维护脚本。用静态检查和官网源码副本验证。

## 完成情况

### 第 1 轮

- 阶段：开发
- 执行者：Codex（GPT-6）
- 日期：2026-12-13
- 结论：开发完成，进入待验收。
- 记录：中英双语发布文案、两份 README 和官网工具齐备。首发草稿版本暂按 Helm Chart 的 `v0.1.0`，发布日期随正式发布确定；样例与数值对账边界已写入发布材料。

### 第 2 轮

- 阶段：Code Review（自审）
- 执行者：Codex（GPT-6）
- 日期：2026-12-13
- 结论：通过，待开发负责人验收。
- Findings：无。
- 记录：核对 152 两张截图的画面和字节，检查 Markdown 链接、Python 语法与提交差异。用官网归档源码副本及替代 HTTP 响应重放预览、成功写入、幂等、形态偏差与拒绝写入路径。

## 完成记录

- 发布文档：`CHANGELOG.md`、`docs/releases/first-release-notes.md`、`docs/releases/README.md`。
- README 与图片：`README.md`、`README.zh-CN.md` 和 `docs/demo/toa-metrics/screenshots/{metrics-overview,metrics-disclosure}.png`。两张图与 152 交付分支 `d27bc3a` 一致。
- 官网脚本：`scripts/update-website-release-links.py`。按归档官网 `b17c845:beework-website/index.html` 校验两份 clone / cd 命令和两处 LICENSE 链接。只有 `--apply` 且通过公开可见性、匿名 clone 和 LICENSE 验证后才写文件。
- 验证：`git diff --check`、`python3 -B` 定向检查通过。官网副本覆盖预览不访问网络、变更前后结构验证、重复应用、LF / CRLF、私有或错误目标、clone 或 LICENSE 响应异常、权限保留和写入前文件改动。
- 无应用接口、迁移或运行时变更。本轮未起隔离栈、未接第三方引擎，官网脚本未对实际官网执行。遗留为仓库公开后的真实匿名访问及官网发布验证，以及演示已有的业务结果权威来源对账。

## 完成情况（续）

### 第 3 轮

- 阶段：异构验收（派单 158）
- 执行者：GitHub Copilot CLI（mai-code-2-flash）只读评审，Codex（GPT-6）独立复核
- 日期：2026-12-13
- 结论：通过，批准合入 main，任务转已完成。
- Findings：无。
- 记录：评审远端提交 `3f59c48`。首轮将内部任务规格纳入公开文案扫描，按验收范围重跑后 verdict 为 `PASS`。双语文案、三种部署方式和三项指标口径一致，公开材料及两张截图无内部编号。

## 验收完成记录

- 验收记录更新任务文档、看板和开发状态。应用接口与迁移均无变更。
- `git diff --check`、合并预演树中 22 个仓库链接与锚点、两张截图 Git blob 一致性及目视检查通过。`python3 -B` 用归档官网源码和替代 HTTP 响应验证离线预览、异常响应拒写、成功应用、重复应用、CRLF、模板偏差、文件并发变化和权限保留。
- 本轮未启动隔离栈、未连接第三方引擎、未修改实际官网。真实匿名访问及官网发布验证留待仓库公开后执行。

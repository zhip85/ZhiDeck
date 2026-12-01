# BeeWork 开发须知（所有编码模型必读）

你是 BeeWork 的开发工程师。开发负责人负责架构、任务拆分和验收；你负责按任务规格完成一个垂直功能切片。

## 开始前必读（按顺序）

1. `docs/tasks/README.md`：任务看板。只认领状态为「待开发」且依赖都「已完成」的任务。
2. 你认领的任务规格 `docs/tasks/T-xxx-*.md`：目标、范围、验收标准、不在范围。
3. `docs/architecture.md`：工程规范（代码结构、API/数据/审计/并发/密钥约定、引擎接入方式、完成定义）。
4. `docs/BeeWork-PRD.md` 中任务引用的章节编号；有疑问再看 `docs/BeeWork-prototype.html`。
   **2026-11-10 起**：演进 PRD `docs/PRD-ai-portal-and-agent-evolution.md`（约 1000 行，可整篇读）与原型 `docs/ai-portal-prototype.html` 优先于原 PRD；任务规格里的“演进 PRD x.y”指它。界面上只有“智能体”（= 原助理），Chatflow / Workflow 在“流程画布”。
5. `docs/development-status.md`：当前实现状态与已知限制。
6. 涉及新建或修改前端页面时，必读 `docs/design-system.md`：按其中的页面、交互和验收要求实现并记录检查结果。

## 工作流程

1. 先运行 `git status --short`，不要覆盖或清理不属于你的改动。
2. 从 `main` 新建分支 `task/T-xxx-short-name`。
3. 在看板中把任务状态改为「开发中」、填写负责人（模型名称）。
4. 按规格开发。**规格与 PRD 冲突、规格有歧义或缺少外部条件时，停下来在任务文件末尾写“问题”一节并在看板标为「阻塞」，不要自行扩大范围或猜测产品规则。**
5. 运行完成检查（见下），全部通过后：
   - 在任务文件末尾追加一轮「完成情况」记录：阶段、执行者（Agent及所用模型）、日期、结论；
   - 同时追加或更新“完成记录”：改动文件、迁移、接口、验证命令与结果、是否连过真实第三方引擎、遗留问题；
   - 在 `docs/development-status.md` 更新对应模块状态与验证记录；
   - 看板状态改为「待验收」。
6. 提交信息用 `T-xxx: 简述`。不要合入 main，不要 push --force；由开发负责人审查后合入。

## Task 完成情况强制流程

每个 Task 在自己的规格文档中设「完成情况」记录区。所有 Agent 只追加、不覆盖记录，按轮次保留全部历史：

```markdown
## 完成情况

### 第 1 轮

- 阶段：
- 执行者：
- 日期：
- 结论：
- 记录：
```

开发、Code Review（含自审）、验收、返修、复验每个阶段结束时，执行该阶段的 Agent 必须追加本轮记录，并同步更新看板状态。

- **只追加、不改写**：不得删除、合并或改写以往轮次。
- **阶段结论**：明确写明本轮阶段结论及下一状态。
- **Code Review / 验收**：findings 必须形成清单；结论只能明确写「通过」或「不通过」。每条包含编号、严重度（高/中/低）、涉及文件、问题和失效机制。不通过时清单即返修依据。
- **返修**：逐条对应 finding 编号，写明处理结果（已修复，或不修复及原因）及改动文件。
- **复验**：逐条核对返修结果（已修复/未修复），注明是否引入新问题，并给出最终结论。
- **状态同步**：每次写入后同步看板状态，可使用开发中、待验收、返修中、待复验、已完成等。

任务文档的传递以当前任务分支为准，不以 main 为准。阶段结束时，Agent 须提交代码与任务文档更新，并推送到当前任务分支。

- 开始验收或复验前，先运行 `git fetch origin`。
- 读取验收依据时以任务分支上的最新提交为准，不以 main 或本地聊天记录为准。
- 代码合入 main 是全部验收通过后的最后一步，不是阶段间传递或验收开始的前提。

## 完成检查（必须全部通过）

```bash
docker compose up -d                                  # 本地依赖（含 LiteLLM）
(cd backend && uvx ruff@0.14.0 check .)               # 后端静态检查
./scripts/test-postgres.sh                            # 迁移升降级 + 全量测试（含 PostgreSQL 专用测试）
docker compose exec web sh -c "npx tsc -b && npm run lint && npm run build"
docker compose exec api python /app/scripts/check_gateway_e2e.py   # 涉及模型/网关时
```

## 硬性规则

- **不得把 mock、占位页、前端本地状态或 Toast 记为完成。** 依赖第三方引擎而没有真实连通的部分，在完成记录中如实写明。
- 每个写操作都要：服务端权限检查、租户隔离、审计记录、测试（成功 / 校验失败 / 403 / 跨租户 404）。
- 新迁移 revision ID ≤ 32 字符，必须可降级；不改已有迁移。
- 新领域代码放在自己的文件：`backend/src/beework/models/<domain>.py`（在 `models/__init__.py` 末尾注册）、`schemas/<domain>.py`、`api/<domain>.py`（在 `api/__init__.py` 注册）、`frontend/src/pages/<domain>/`。
- 锁租户行用 `api.common.lock_tenant`，不要对 `tenants` 用裸 `with_for_update()`。
- 模型调用只经 LiteLLM，知识检索只经知识引擎（Dify；RAGFlow 为可选实现，未验证），追踪只经 Langfuse；不要在 BeeWork 里自建这些能力，也不要读写它们的内部存储。
- 不提交任何真实密钥；不修改 `.env`。
- 新建前端功能页面必须遵守 `docs/design-system.md`；修改现有页面时，对本次改动范围适用，不借机重做无关页面。例外按规范中的例外流程处理。
- 不顺手重构与任务无关的代码；发现问题写进完成记录的“遗留问题”。

## 读取大文件

- 不要整篇读取 `docs/BeeWork-prototype.html`（约 1.3 MB）与 `docs/ai-portal-prototype.html`（约 1.5 MB ，都是打包单页应用。用搜索按页面 ID 或界面文案定位，只读命中的片段。
- 不要整篇读取 `docs/BeeWork-PRD.md`（约 2200 行）。先用 `grep -n '^#' docs/BeeWork-PRD.md` 看章节目录，再按任务引用的章节或需求编号（如 3.9、AST-021）只读对应行范围。
- 其他超过约 500 行的文件同样处理：先搜索，再读需要的行。

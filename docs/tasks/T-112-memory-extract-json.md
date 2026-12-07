# T-112 修复 memory.extract 的 JSON 响应处理

基线为任务 110 的诊断报告 `110-memory-extract-diagnose.result`。相关模块是 [T-056 长期记忆](./T-056-oc-memory.md)，需求见原 PRD 3.6.4 与演进 PRD 9.3。

## 范围与验收

1. 抽取请求经 LiteLLM 发送 JSON mode，单独使用低温和输出预算。提示词限制条目数与摘要长度。用请求级测试确认同一模型的记忆比对调用仍使用常规参数，用真实主模型和备用模型验证 LiteLLM 的参数处理。
2. 从字符串或文本块提取输出，依次尝试完整对象、围栏内对象、带说明文字的唯一完整对象。区分多个对象、截断及显式拒绝。Pydantic 校验通过后才写入。格式或结构校验失败时，用原对话纠错一次。截断时要求更短的回复。纠错仍失败则由现有队列处理。
3. 失败日志只记录会话 ID、Run ID、请求与响应模型、内容类型与长度、结束原因、输出 token 数和失败类别。任务错误仅包含安全的失败分类。

## 完成情况

### 第 1 轮

- 阶段：开发
- 执行者：Codex（GPT-6）
- 日期：2026-12-07
- 结论：实现与本地回归通过。看板标为「阻塞」，等待 Docker 环境完成集成验证。
- 记录：实现提交 `2987cd2`。抽取通过单次请求的 `extra_body` 发送 JSON mode，保留 LiteLLM 现有的请求元数据、备用模型和 `drop_params` 配置。抽取使用非流式响应读取结束原因和用量，温度 0，输出预算 1536 token。提示词初次要求 UserMemory、Profile 各最多 4 条、每条 80 字，摘要 160 字。截断纠错改为各最多 2 条、每条 50 字，摘要 80 字。

## 完成记录

- 改动文件：`backend/src/beework/memory.py`、`backend/tests/test_memory.py`。未新增迁移或接口。
- 验证：锁定依赖环境下以 `PYTHONPATH=src python -m unittest discover -s tests -p <文件名> -v` 运行 `test_memory.py` 40 项、`test_worker.py` 18 项、`test_runtime.py` 28 项，全部通过。先导入 `beework.main` 后运行 `test_portal_profile.py`，14 项通过。该套件单独发现时存在应用导入环。`ruff 0.14.0 check backend` 和 `git diff --check` 通过。
- 未验（沙箱限制）：`docker compose up -d`、`./scripts/test-postgres.sh`（迁移升降级和 PostgreSQL 全量）、Compose 前端类型检查、Lint 与构建。
- 未验（沙箱限制）：`check_gateway_e2e.py`、`check_runtime_e2e.py`、真实主模型和备用模型的 JSON mode 参数处理、真实 Worker 自动结束会话入队及记忆读回。Docker socket 拒绝访问，提权请求失败。本轮只用 HTTP 模拟传输验证请求契约。

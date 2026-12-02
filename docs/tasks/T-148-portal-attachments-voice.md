# T-148 员工端附件与语音输入

**版本**：V1.0　**依赖**：T-143、T-121（对象存储与病毒扫描）　**PRD**：演进 PRD 11.5、17.4
**外部条件**：OpenAI API Key（仅后续语音转写）

## 当前优先级调整（2026-12-01）

- 本期先实现附件能力（范围第 1 项）；语音输入（范围第 2 项）优先级降低，不纳入本期实现和验收，也不阻塞附件交付。
- 语音需求与模型选型保留，待后续排期并具备 OpenAI API Key 后再实施；本期不新增语音模型目录或转写接口。
- 本期附件白名单为 PDF、DOCX、TXT、Markdown；单文件上限 10 MB，每条消息最多 5 个附件。
- 门户附件占用计入租户现有 `storage_gb` 套餐配额，与知识库文档共享。
- 本期验收只覆盖附件接口的 403；语音转写接口随语音延期，不在本期实现与验收范围。

## 模型选型（开发负责人决定，2026-11-10，可逆）

- 默认语音转写模型 **OpenAI `gpt-4o-mini-transcribe`**，经 LiteLLM 的 `/audio/transcriptions` 调用（与对话模型同一网关、同一租户虚拟 Key 计费与限流）；中英文混说准确率够用、单价低、无需自建服务。备选 `gpt-4o-transcribe`（更准、更贵），由平台在模型目录中切换。
- 平台模型目录新增模型类型 `speech_to_text`；租户在“模型与环境”中启用并设默认，门户语音输入使用该默认；未启用时语音入口不显示。
- 中国大陆区域部署需要境内模型时在 T-131 另选（如阿里云 Paraformer / 通义听悟，经 LiteLLM 或适配层），不影响本任务接口。

## 范围

1. 附件：门户设置开启“文件上传”时显示；文件类型白名单、大小上限、病毒扫描（T-121）通过后才能随消息提交；文件按租户与员工隔离存储，随会话保留期清理；运行时作为本轮上下文提供给智能体（解析方式开工时定，不写入知识库）。
2. 语音：门户设置开启“语音输入”时显示麦克风；浏览器录音权限提示；音频经 LiteLLM 调用租户启用的 `speech_to_text` 默认模型转成文字填入输入框，不自动发送；失败可重试。音频不落盘或按最短保留期删除。
3. 关闭开关后上传与转写接口 403。

## 验收标准

- [x] 附件通过扫描后可作为消息上下文提交；超限、非白名单或扫描未通过的文件被拒；关闭上传开关后接口返回 403；其他员工不可读取附件。

## 完成情况

> 以下内容只追加、不得覆盖或删除以往轮次。阶段结束时由执行该阶段的 Agent 按第 1、2、3……轮追加记录，并同步更新看板状态。

### 实现与自测（2026-12-02，opencode）

#### 实现范围

- 附件：`portal_attachments` 新表（迁移 `0095_portal_attachments`，可降级）；上传 `POST /api/v1/portal/me/attachments?filename=...` 与未提交附件删除 `DELETE /api/v1/portal/me/attachments/{attachment_id}`；对话请求新增 `attachment_ids`（每条消息最多 5 个、不可重复），历史消息返回 `attachments`。
- 校验与隔离：白名单 PDF / DOCX / TXT / Markdown，单文件 10 MB；校验扩展名、文件头与真实内容；真实 ClamAV 扫描通过后才落盘；按租户 + 员工隔离存储，其他员工 / 租户读取返回 404；关闭门户“文件上传”后上传与带附件对话返回 403。
- 配额与生命周期：附件计入租户 `storage_gb` 配额，与知识库文档共享；未提交附件可按保留期清理，已关联会话的附件随会话保留期清理，均写审计。
- 上下文：附件文本在本轮作为上下文提供给智能体，不写入知识库；DOCX 读取 `word/document.xml`，PDF 用 pypdf 提取文本，扫描件 / 纯图片 PDF 无文本时明确拒绝。
- 前端：门户输入区在开关打开时显示附件按钮、上传中状态、失败提示与附件 chip；发送后消息展示附件名；语音麦克风仍按延期范围显示“即将开放”。

#### 验证命令与结果

- `docker compose run -T --rm --no-deps api sh -c "pip install -q ruff==0.14.0 && cd /app && ruff check ."`：通过（All checks passed）。
- `./scripts/test-postgres.sh`：迁移升级 / `alembic check` / 降级 base / 再升级通过，**2043 项测试全部通过（497.670s）**；含 `test_portal_chat` 40 项（附件 8 项）与 PostgreSQL 附件并发 2 项。
- `docker compose exec -T web sh -c "npx tsc -b && npm run lint && npm run build"`：tsc / build 通过；lint 0 error（12 条既有 warning）；构建仅保留既有大 chunk 提示。`npm run i18n:check` 通过；`npm run style:check` 仍报 `App.css` 5 处既有 px 字号（HEAD `6bc7f39` 已存在，非本任务改动）。
- 真实解析 / 存储 / 扫描脚本：真实 DOCX（zip + `word/document.xml`）、PDF（pypdf strict）、TXT、Markdown 解析通过；本地对象存储写入 / 读取 / 删除通过；真实 ClamAV 容器扫描 `clean` 与 EICAR `infected` 均符合预期。

#### 真实第三方服务

- **ClamAV：已连真实容器验证**（clean / EICAR）。
- **S3：未连真实服务**；本轮只验证本地对象存储，S3 适配器仍为单测与离线签名验证（与 T-121 的限制一致）。
- 未涉及模型网关 / LiteLLM，附件只作为本轮文本上下文，不做多模态模型调用。

#### 验收中发现并修复的既有问题

- `test_portal_seat_check` 发现既有员工端接口 `POST /portal/me/model-config/notice` 未挂 `require_portal_seat`，已补上门户席位依赖；该接口不是附件功能，但会阻断全量回归。
- 全量 Ruff 发现 `scripts/check_usage_e2e.py` 与 `scripts/memory_eval.py` 的 3 处既有未使用导入 / 变量，已做最小清理。

#### 遗留 / 说明

1. 语音输入按 2026-12-01 调整延期，本期未实现转写接口，麦克风入口保持“即将开放”。
2. S3 与真实生产对象存储未验证；ClamAV 本轮已真实连通，但生产环境的扫描策略与容量仍需部署时确认。
3. PDF 只支持可提取文本的文件；扫描件 / 纯图片 PDF 会提示不支持，未接 OCR。
4. 前端 lint 保留 12 条既有 warning，未在本任务范围内处理。
5. 已合入本地 main，尚未推送。

### 第 1 轮独立验收（2026-12-02，Codex）

- 合并到本地 `main` 后，重新运行 `./scripts/test-postgres.sh`：迁移升级、`alembic check`、降级 base、再升级通过；全量后端 2043 项通过（532.807 秒）。包括 T-148 门户附件用例与 PostgreSQL 并发用例。
- `docker compose exec -T web sh -c 'npx tsc -b && npm run lint && npm run build && npm run i18n:check'`：类型检查、lint、构建与 i18n 检查通过；lint 0 errors、12 条 warnings，构建保留既有大 chunk 提示。
- ClamAV 服务可连接（PING/PONG）。真实 clean / EICAR 扫描证据见实现自测记录，本轮未重复提交 EICAR 样本。
- Ruff 本轮未能独立复跑：临时容器中的 Ruff 安装步骤无结果，运行容器未预装 Ruff。实现自测记录已有 Ruff 全仓通过结果。
- `git diff --check` 通过。附件功能验收通过；S3 / 生产对象存储及 PDF 扫描件 OCR 仍按上列遗留说明。

# T-121 对象存储适配与上传病毒扫描

**版本**：V1.0（生产门禁，可提前）　**依赖**：T-002　**PRD**：NFR-006（存储路径带 tenant_id）、NFR-009（上传病毒扫描）、NFR-018（存储插件化）

## 范围

1. `ObjectStore` 接口与实现：本地文件系统（开发/CI）与 S3 兼容（boto3）；对象键统一 `tenants/{tenant_id}/{domain}/{id}/...`；签名下载 URL；生命周期删除。对象存储产品选型属于部署决策，注意 technical-plan 的许可门禁（不默认引入 MinIO 作为分发组件）。
2. 迁移已有的本地暂存用法（文档暂存 T-031、Skill 包 T-074、导出文件 T-086、Logo T-090、工单附件 T-101）到该接口。
3. 病毒扫描：`MalwareScanner` 接口 + ClamAV（clamd）实现，Compose 可选 profile（内存约 1 GB，开发机默认不启动）；上传后状态 `scanning` → `clean` / `infected`（隔离，不可下载、不可转交 RAGFlow）；扫描器不可用时按配置“阻塞等待”（生产默认）或“跳过并标记”（开发默认）。
4. 文件类型校验统一放在这里（扩展名 + 魔数嗅探 + 大小）。

## 验收标准

- [x] 测试：EICAR 测试文件被识别为 infected 并拒绝后续处理；不同租户前缀不可互访（签名 URL 不能越权）。


## 完成情况

> 以下内容只追加、不得覆盖或删除以往轮次。阶段结束时由执行该阶段的 Agent 按第 1、2、3……轮追加记录，并同步更新看板状态。

## 完成记录

分支 `task/T-121-object-store`。**迁移 `0064_upload_scan`**（`knowledge_documents` 与 `skills` 加 `scan_status`、`scan_signature`；既有行读作 `skipped`）。**新增依赖 `boto3`**（Apache-2.0，经你同意）。

**对象存储**（`object_store.py`，`file_store.py` 变成它的薄封装，原有调用方不改）：`ObjectStore` 接口 + `LocalStore`（原有的本地目录行为不变：UUID 键、路径不得逃出根目录、先写 `.part` 再改名）+ `S3Store`（boto3，端点 / 桶 / 区域 / 密钥来自环境变量，`virtual` 或 `path` 寻址，适合阿里云 OSS、腾讯云 COS）；`OBJECT_STORE=local|s3` 选择，未知值直接报错。**键统一为 `tenants/{tenant_id}/{domain}/…`**（`tenant_key()` 是唯一的构造方式，每一段只允许 `[A-Za-z0-9._-]`）；新文档与 Skill 包用新键，**旧键（`{tenant}/{kb}/{doc}`、`skills/{tenant}/…`）照旧可读**。**签名下载链接**：`signed_url_for(key, tenant_id, filename)` 只给属于该租户的键签；本地存储给 `/api/v1/files/download?token=…`（HMAC，带过期时间，无需会话），S3 给预签名 URL（带 `attachment` 与 `application/octet-stream`）；新接口 `GET /knowledge-bases/{kb}/documents/{id}/download-link`（权限 `knowledge:view`，默认 5 分钟）。

**病毒扫描**（`malware.py`）：`MalwareScanner` 接口 + `ClamdScanner`（clamd `zINSTREAM` 协议，不需要额外依赖）。状态 `scanning` → `clean` / `infected` / `skipped`。知识库文件在入库任务里先扫描再交给知识引擎；Skill 包在安全检查任务里先扫描再打开。检出病毒：文档变为失败（“文件检出病毒，已隔离”）、不可下载（下载与签名链接都返回 409 `knowledge.quarantined`）、重新索引也不会放行、复制知识库时不复制；Skill 包失败并保持草稿。扫描器不可用：`SCAN_UNAVAILABLE=block`（生产）抛错让任务退避重试，文件一直是 `scanning`；`skip`（开发默认）放行并标记 `skipped`。`MALWARE_SCANNER=off` 时全部为 `skipped`。compose 增加可选 `clamav` 服务（profile `clamav`，GPL-2.0，作为独立容器运行，不随 BeeWork 分发）。

**文件类型校验**（`file_types.py`）：扩展名、魔数（PDF 头、DOCX 的 `word/document.xml`、文本无 NUL 且可按 UTF-8 / GB18030 解码）集中在这里，知识库上传改为调用它；大小限制仍在知识库模块里（50 MB）。

**接口变化**：文档响应多了 `scan_status`；`can_download` 在 `scanning` / `infected` 时为假。

**验证**：ruff；新增 `test_object_store`（键构造与跨租户拒绝、旧键兼容、本地存储往返与路径逃逸、签名链接的租户绑定 / 篡改 / 过期、S3 用 mock 客户端与**真实 boto3 客户端（离线）**检查请求形状与预签名链接、clamd 假服务端上 **EICAR 被识别为 infected** 且多分片干净数据为 clean、扫描器不可用的两种策略、被感染文件不会到达知识引擎且下载 / 签名链接 / 重新索引都被拒、干净文件的签名链接可在无会话时下载、阻塞策略下文件保持等待并在扫描器恢复后完成）与 `test_skills` 一项（被感染的 Skill 包被隔离、干净包不受影响）；既有两项测试随新键布局与“扫描完成后才能下载”更新；`scripts/check_knowledge_e2e.py`（Dify 假引擎）增加扫描状态与签名链接断言，**在真实栈（PostgreSQL + Worker + 本地存储）上通过**（开发栈没有扫描器，状态是 `skipped`）；后端全量 1611 项：sqlite 通过（其中 `test_skills` 两项是跑的过程中才修的，单独重跑通过）；PostgreSQL 只有 `test_webhooks` 一项错误（容器里没有挂载 `docs/`，读不到 `docs/webhooks.md`，与本任务无关），迁移升降级与 `alembic check` 通过。

**没做或要注意**
1. **S3 没有连过真实服务**：只有 mock 与离线的真实 boto3 客户端；真实 OSS / COS 的读写、预签名链接、桶权限没有验证。需要一个测试 bucket 和密钥（放 `.env`）。
2. **没有连过真实 ClamAV**：clamd 协议用测试里的假服务端验证；真实 clamd 对压缩包会解压扫描、对超大文件有 `StreamMaxLength` 限制（超出会返回错误，当前按“扫描器不可用”处理），需要在真实 ClamAV 上抽测。
3. **规格里列的其他暂存用法**：导出文件（T-086）、Logo（T-090）、工单附件（T-101）这几个任务还没做，做的时候直接用 `tenant_key` 与 `file_store`；已有的两处（知识库、Skill 包）已迁移。
4. 旧键的文件不会自动搬到新键，也没有存量文件的补扫描；既有行记为 `skipped`。
5. 生命周期删除（按期限清理）只有“删除文档时删文件”，没有按规则的过期清理，留给 T-105 / T-130。
6. 开发栈的 api / worker 镜像已重建（含 boto3）。重建要重装全部依赖，约 15 分钟。

## 验收记录（2026-11-15）

EICAR 识别并隔离、签名 URL 绑定租户均有测试（`test_object_store`）。S3 与 ClamAV 没有连过真实服务。
后端全量测试（sqlite）通过。

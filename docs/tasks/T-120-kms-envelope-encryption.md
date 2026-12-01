# T-120 KMS 信封加密与密钥轮换

**版本**：V1.0（生产门禁）　**依赖**：无（越早越好）　**PRD**：NFR-008、PLT-081（企业版加密密钥）、technical-plan“首发部署区域与 KMS”
**外部条件**：生产 KMS 选型（随部署区域决定）；未决定前只交付接口、本地实现与 Vault Transit 实现

## 范围

1. `KeyProvider` 接口：`encrypt_dek`、`decrypt_dek`、`rotate`；实现：`local`（开发，主密钥来自环境变量）、`vault_transit`（开源，可私有化）、云 KMS 适配器（选型确定后实现）。
2. 信封加密：每租户一把数据密钥（DEK），密文字段格式带 `key_version`；替换 `model_secrets` 当前的 Fernet 单密钥方案，覆盖所有 secret 字段（模型 Key、BYOK、渠道凭证、MCP/OAuth 令牌、Webhook 签名密钥、SSO 客户端密钥、LDAP 密码）。
3. 迁移：后台任务把旧密文重新加密为新格式，可中断续跑；读取兼容新旧两种格式直到迁移完成。
4. 轮换：主密钥轮换不需要重加密数据（只重加密 DEK）；DEK 轮换任务按租户执行。
5. 企业版客户自有密钥：租户 DEK 由客户提供的 KMS 密钥包裹（配置项预留 + Vault 实现验证）。
6. 运维文档：密钥丢失、轮换、应急吊销流程。

## 验收标准

- [x] 测试：新旧格式兼容读取；迁移可续跑且幂等；错误密钥解密失败不泄露明文；日志中无密钥材料。


## 完成情况

> 以下内容只追加、不得覆盖或删除以往轮次。阶段结束时由执行该阶段的 Agent 按第 1、2、3……轮追加记录，并同步更新看板状态。

## 完成记录

分支 `task/T-120-kms`（基于 `task/T-121-object-store`，并带上了看板调整分支；合入顺序：T-121 先，再本任务）。**迁移 `0065_data_keys`**（表 `data_keys`，每个范围最多一把“生效”的密钥，由部分唯一索引保证）。

**做了什么**
- `KeyProvider` 接口（`kms.py`）：`encrypt_dek`、`decrypt_dek`、`rewrap`、`rotate`；实现 `local`（主密钥在环境变量 `KMS_LOCAL_KEYS`，`版本:密码`，最大版本生效；留空 = 版本 1 由 `MODEL_CREDENTIALS_SECRET` 派生）与 `vault_transit`（Vault / OpenBao Transit：`encrypt`、`decrypt`、`rewrap`、`keys/<名>/rotate`；`key_ref` 可指定另一把 Transit 密钥）。云 KMS 适配器未做（等部署区域）。
- 信封加密（`model_secrets.py`）：每租户一把 DEK（平台自己的密文用 `platform` 范围），DEK 只以被包裹形式存 `data_keys`；密文格式 `bw1.<数据密钥 ID>.<Fernet 令牌>`；旧格式（裸 Fernet 令牌）仍可读；解不开时只抛“凭证无法解密，请检查密钥配置”，不带原因、密文或密钥。进程内缓存解开的 DEK 5 分钟。
- **所有 secret 字段都改到新函数**：模型 Key、AI 网关虚拟密钥、MCP 与 API 插件的令牌和 OAuth 凭证、Dify 连接 Key、渠道凭证、Webhook 签名密钥、MFA 密钥、Slack 地址、邮件任务载荷。调用方式：有行对象的用 `seal(行, 明文)` / `unseal(行, 密文)`（取该行所在会话与租户），没有的用 `encrypt_secret(db, 明文, 租户)` / `decrypt_secret(db, 密文)`。**这改了 12 个业务文件里的调用与 7 个测试文件**；有几处因此要求“先 `db.add` 再加密”（Webhook 创建、Dify 连接创建）。
- 迁移（`key_rotation.py`）：任务 `kms.reencrypt` 分批（200 条一批，每批独立提交，满批则自己排下一批）把旧格式与退役密钥下的密文改写到当前密钥；可中断续跑、重复运行不改任何东西、读不了的密文跳过不动。主密钥轮换 `kms.rotate_master`：轮换提供方的主密钥并重新包裹全部 DEK，**数据密文不动**。租户 DEK 轮换 `kms.rotate_tenant_dek`：新建 DEK 并设为生效，旧的退役保留，再排一次重新加密；可带客户自有密钥名，之后的轮换沿用。
- 运维：`scripts/kms_admin.py`（status / reencrypt / rotate-master / rotate-tenant），文档 `docs/kms-operations.md`（工作方式、首次迁移、两种提供方的主密钥轮换、租户轮换、客户自有密钥、密钥丢失 / 泄露处理、备份注意）。

**验证**：ruff；新增 `test_kms` 17 项（本地提供方包裹 / 错误主密钥不泄露 / 新旧主密钥并存与重新包裹、Vault 按文档接口调用（假 Vault）与错误不带令牌、每租户独立 DEK 与格式、旧密文可读且被标记、损坏或错误密钥的失败信息不泄露、日志里没有明文与密钥、迁移分批续跑且幂等、读不了的密文原样保留、轮换主密钥只重新包裹不改数据、租户 DEK 轮换后旧密文仍可读且被追平、跨租户互不影响、客户密钥名继承、每范围至多一把生效密钥、缓存在重新包裹后清空）；既有 7 个测试文件随新函数更新；**真实栈（开发库 PostgreSQL）**：迁移已执行，`kms_admin.py reencrypt` 把开发库里 52 条旧格式密文全部改写（`status` 显示剩余 0、4 个范围），之后 `check_open_api_e2e.py` 在真实栈（PostgreSQL + LiteLLM mock_response + Worker）上通过（42 项，包含模型、渠道、对话与网关密钥）；后端全量 1629 项：sqlite 全部通过（跳过 26 项）；PostgreSQL 只有 `test_webhooks` 一项错误（容器里没有挂载 `docs/`，与本任务无关），迁移升降级与 `alembic check` 通过。

**没做或要注意**
1. **Vault 只对假服务验证过**，没连过真实 Vault / OpenBao；客户自有密钥同样。生产 KMS（云厂商）未选型，适配器未写。
2. 重新加密是**手动触发**（`kms_admin.py reencrypt`），没有加到定时任务；首次部署后需要执行一次，直到 `status` 为 0。
3. 邮件任务载荷里的加密内容是短期的（任务做完即无用），没有纳入迁移，但新写入的用新格式，旧的仍可读。
4. **DEK 在 DB 里只有被包裹的形式，但主密钥 `local` 模式下就在环境变量里**：这只比之前的单密钥方案多了“可轮换、每租户隔离”，安全性取决于是否换成 Vault 或云 KMS。
5. 没有对整个系统的日志做过扫描，只有本任务相关路径的日志测试。
6. 轮换主密钥后，**其他进程**的 DEK 缓存最多 5 分钟后才使用新包裹；`local` 轮换前必须保留旧版本密码直到 `rotate-master` 完成。

## 合入前评审（2026-11-15）遗留

合入时已修：下载令牌含非 ASCII 字符会 500、`scan_status` 默认值不一致、0065 降级会销毁数据密钥表（现在表非空时拒绝降级）。以下**没修**，建议后续处理：
1. `kms.reencrypt` 每批都从头读全部表，数据量大时变慢；`needs_reencryption` 不核对密钥范围与行的租户是否一致（`UserMfa` 无租户，用平台范围）。
2. `rotate_master` 对客户自有密钥（`key_ref`）比较的是默认密钥的版本；`local` 提供方下没有新版本时会报成功但什么也没做。
3. 数据密钥在每个进程内缓存 5 分钟，Vault 主密钥被吊销后最多 5 分钟内其他进程仍能解密。
4. `rotate_tenant_dek` 在新密钥提交前就排了重新加密任务，极端情况下任务先跑会漏掉旧密文。
5. 签名下载接口不在下载时复核扫描状态，且整份文件读入内存（T-121）；URL 文档抓取失败会一直停在 `scanning`，扫描器恢复后不会重扫曾被跳过的文件。

## 验收记录（2026-11-15）

新旧格式兼容、迁移可续跑且幂等、错误密钥不泄露、日志无密钥均有测试（`test_kms`）。Vault 与客户自有密钥只对假服务验证过。
后端全量测试（sqlite）通过。

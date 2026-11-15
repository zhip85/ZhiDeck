# 密钥管理运维手册（T-120）

## 它是怎么工作的

BeeWork 里所有“密文字段”（模型 Key、渠道凭证、MCP / API 插件令牌、Webhook 签名密钥、MFA 密钥、AI 网关虚拟密钥、Slack 地址）都用**信封加密**：

- 每个租户一把**数据密钥（DEK）**，平台自己的密文（模型 Key、MFA）用 `platform` 这把；
- DEK 只以**被包裹的形式**存在数据库表 `data_keys`，包裹它的**主密钥**由密钥提供方保管；
- 密文字段格式：`bw1.<数据密钥 ID>.<Fernet 令牌>`。T-120 之前写入的旧格式（一个裸 Fernet 令牌，用 `MODEL_CREDENTIALS_SECRET` 加密）仍然可读，由后台任务逐步改写。

提供方：

| `KMS_PROVIDER` | 主密钥在哪里 | 适合 |
|---|---|---|
| `local` | 环境变量 `KMS_LOCAL_KEYS`（`版本:密码`，逗号分隔，最大版本号生效）；留空 = 版本 1，由 `MODEL_CREDENTIALS_SECRET` 派生 | 开发、小型单机 |
| `vault_transit` | HashiCorp Vault / OpenBao 的 Transit 引擎（`VAULT_ADDR`、`VAULT_TOKEN`、`VAULT_TRANSIT_KEY`），主密钥不出 Vault | 私有化、生产 |

云 KMS（阿里云 KMS / 腾讯云 KMS 等）适配器在部署区域确定后实现，接口是 `kms.KeyProvider`。

## 常用命令

```bash
docker compose exec api python /app/scripts/kms_admin.py status
docker compose exec api python /app/scripts/kms_admin.py reencrypt
docker compose exec api python /app/scripts/kms_admin.py rotate-master
docker compose exec api python /app/scripts/kms_admin.py rotate-tenant <租户ID> [客户自有密钥名]
```

这些命令只入队任务，由 Worker 执行；输出里不会出现任何密钥、被包裹的密钥或明文。

## 首次启用 / 把旧密文迁到新格式

1. 部署新版本并执行迁移（`0065_data_keys`）。
2. `kms_admin.py reencrypt`：Worker 分批改写（每批 200 条，每批独立提交，完成后自己再排下一批）。可以随时中断，重新执行即可，已改写的不会重复处理。
3. `kms_admin.py status` 看到 `secrets still on old keys: 0` 即完成。迁移完成之前新旧格式并存，两种都能读。

## 轮换主密钥（不需要重新加密数据）

`local`：
1. 在 `KMS_LOCAL_KEYS` 里**增加**新版本并保留旧的，例如 `2:新密码,1:旧密码`，重启 api 与 worker。
2. `kms_admin.py rotate-master`：把所有 DEK 用新主密钥重新包裹。数据密文不动。
3. 确认 `status` 正常、业务无报错后，再把旧版本从 `KMS_LOCAL_KEYS` 里去掉。**在此之前不要删旧版本**，否则还没重新包裹的 DEK 打不开。

`vault_transit`：`rotate-master` 会在 Vault 里轮换 Transit 密钥并对所有 DEK 做 `rewrap`；Vault 里的旧版本在确认完成前不要禁用。

## 轮换某个租户的数据密钥

`kms_admin.py rotate-tenant <租户ID>`：为该租户生成新 DEK 并设为生效，旧 DEK 保留（标记为退役，旧密文仍可读），同时排一次“重新加密”任务把该租户的密文改写到新 DEK。完成后旧 DEK 行仍保留，不要手工删除。

## 企业版客户自有密钥

`rotate-tenant <租户ID> <Vault Transit 密钥名>`：新 DEK 由该名字的 Transit 密钥包裹，并且该租户之后的每次轮换都沿用这个密钥名。这一功能目前只在 `vault_transit` 提供方下有意义，且**只用假 Vault 验证过**，没有对真实 Vault 做过。

## 事故处理

| 情况 | 现象 | 处理 |
|---|---|---|
| 主密钥丢失（`local` 的某个版本不在 `KMS_LOCAL_KEYS` 里了） | 用该版本包裹的 DEK 打不开，对应租户的凭证报“凭证无法解密，请检查密钥配置” | 找回该版本的密码加回去。找不回来：这些密文无法恢复，需要让租户重新填写凭证（模型 Key、渠道凭证、Webhook 密钥等）；平台模型 Key 由平台管理员重新录入 |
| `MODEL_CREDENTIALS_SECRET` 被改 | 旧格式（未迁移的）密文打不开 | 改回原值；已经迁到新格式的不受影响 |
| 疑似主密钥泄露 | — | 立即按上面的“轮换主密钥”做，并把旧版本从环境里去掉；**被泄露主密钥包裹过的 DEK 已经暴露**，如果数据库备份也泄露了，还要对每个租户做 `rotate-tenant`，并让租户更换第三方凭证本身（密钥轮换不会改变第三方那边的凭证） |
| 紧急吊销某个租户 | — | 停用租户；需要让其密文彻底不可读时，在确认备份与合规要求后删除该租户的 `data_keys` 行（不可恢复） |

## 备份

`data_keys` 里的包裹后的 DEK 和主密钥必须**分开**备份、分开保管：只有数据库备份没有主密钥，什么都解不开；两者放在一起则等于没有加密。T-122（备份与恢复）会把这一点写进恢复演练。

## 没有做 / 要注意

- 云 KMS 适配器未实现（等部署区域）；Vault 实现只对假服务验证过。
- 日志里没有密钥材料有测试覆盖，但没有对整个系统做过日志扫描。
- 进程内会缓存解开的 DEK 5 分钟；轮换主密钥后本进程的缓存会清空，**其他进程**最多 5 分钟后才使用新包裹。

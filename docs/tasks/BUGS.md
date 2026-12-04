# 问题列表（BUGS）

规矩：整体测试发现的 BUG 一律建表、逐个修复。

- 来源：QA-06 浏览器测试（Codex QA 基线）
- 日期：2026-12-03
- 基线：main@117c912
- 汇总：60 次页面访问、5 个页面问题；41 个流程步骤、9 个失败（32 通过）
- 明细出处（本地产物，不入库）：
  - 页面报告：`.local/qa-regression/117c912/source/.local/qa-report/2026-12-03T07-16-29/report.md`
  - 流程报告：`.local/qa-regression/117c912/source/.local/qa-report/flows-2026-12-03T07-18-01/flows.md`
  - 运行日志：`.local/qa-regression/117c912/results/QA-06-20261203-151624.log`
  - 汇总说明：`.local/qa-regression/117c912/results/QA-06.md`
- 说明：「现象原文」逐条抄录自上述报告，未概括改写；报告未给出严重度，统一标「未定级」。截图文件名随原文保留，位于对应报告目录。

共 14 条：BUG-001 ～ BUG-005 为页面问题，BUG-006 ～ BUG-014 为失败的流程步骤。

另有 BUG-015、BUG-016 来自 T-124 CR-01 运行时验证（第 6 轮），不属于 QA-06，见下方「T-124 CR-01 运行时验证」一节。

---

## 一、页面问题（页面报告，5 条）

### BUG-001 平台首页 /platform（1440px）控制台 404

- 严重度：未定级
- 来源：QA-06（页面报告）
- 状态：待修复
- 现象原文：

```
- **platform** `/platform` (1440px): console errors: Failed to load resource: the server responded with a status of 404 (Not Found)
```

### BUG-002 企业工作台 /（390px）面包屑被 overflow:hidden 截断

- 严重度：未定级
- 来源：QA-06（页面报告）
- 状态：待修复
- 现象原文：

```
- **admin** `/` (390px): text/content clipped by overflow:hidden: div.breadcrumbs
```

### BUG-003 智能体 /assistants（390px）面包屑被 overflow:hidden 截断

- 严重度：未定级
- 来源：QA-06（页面报告）
- 状态：待修复
- 现象原文：

```
- **admin** `/assistants` (390px): text/content clipped by overflow:hidden: div.breadcrumbs
```

### BUG-004 渠道 /channels（390px）面包屑被 overflow:hidden 截断

- 严重度：未定级
- 来源：QA-06（页面报告）
- 状态：待修复
- 现象原文：

```
- **admin** `/channels` (390px): text/content clipped by overflow:hidden: div.breadcrumbs
```

### BUG-005 设置 /settings（390px）面包屑被 overflow:hidden 截断

- 严重度：未定级
- 来源：QA-06（页面报告）
- 状态：待修复
- 现象原文：

```
- **admin** `/settings` (390px): text/content clipped by overflow:hidden: div.breadcrumbs
```

---

## 二、失败的流程步骤（流程报告，9 条）

### BUG-006 设置与门户管理：门户管理员成员页找不到重置密码按钮

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：待修复
- 现象原文：

```
- ❌ **设置与门户管理** › portal admin: members tab has a reset-password button — locator.click: Timeout 4000ms exceeded. · `e2_portal_members.png`
```

### BUG-007 设置与门户管理：发送重置邮件无确认

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：待修复
- 现象原文：

```
- ❌ **设置与门户管理** › sending the reset mail confirms it — locator.click: Timeout 30000ms exceeded. · `e3_reset_sent.png`
```

### BUG-008 设置与门户管理：门户设置中找不到默认智能体选择

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：待修复
- 现象原文：

```
- ❌ **设置与门户管理** › portal settings: default agent select exists — locator.waitFor: Timeout 6000ms exceeded. · `e4_portal_settings.png`
```

### BUG-009 平台后台：租户编辑对话框未能打开

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：待修复
- 现象原文：

```
- ❌ **平台后台** › tenants: edit dialog opens and shows the admin fields — locator.click: Timeout 6000ms exceeded. · `p1_tenant_edit.png`
```

### BUG-010 平台后台：租户编辑对话框尺寸检查超时

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：待修复
- 现象原文：

```
- ❌ **平台后台** › the edit dialog fits the window — locator.boundingBox: Timeout 30000ms exceeded.
```

### BUG-011 平台后台：头像进入账户页失败

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：待修复
- 现象原文：

```
- ❌ **平台后台** › account page opens from the avatar — locator.click: Timeout 4000ms exceeded. · `p5_profile.png`
```

### BUG-012 员工门户：首页未出现「默认问答」与问题

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：待修复
- 现象原文：

```
- ❌ **员工门户** › home offers “默认问答” and questions — locator.waitFor: Timeout 8000ms exceeded.
```

### BUG-013 员工门户：点击问题未发起会话与回答

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：待修复
- 现象原文：

```
- ❌ **员工门户** › clicking a question starts a conversation with an answer — locator.click: Timeout 30000ms exceeded. · `f1_portal_answer.png`
```

### BUG-014 员工门户：会话未出现在侧边栏

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：待修复
- 现象原文：

```
- ❌ **员工门户** › the conversation shows in the sidebar — no sign of the conversation in the list
```

---

## T-124 CR-01 运行时验证（第 6 轮，2 条）

- 来源：`docs/tasks/T-124-deployment.md` 第 6 轮「CR-01 运行时验证」Findings。
- 日期：2026-12-04
- 修复：T-124 第 7 轮（本地提交，未 push）。

### BUG-015 默认 Caddyfile.local 仍指向 web:80，经代理访问前端 502（RV-01）

- 严重度：高
- 来源：CR-01 运行时验证（T-124 第 6 轮）
- 状态：已关闭
- 关闭依据：026 验收通过（2026-12-04），commit 09c1c92。
- 修复摘要：`config/caddy/Caddyfile.local` 改为 `reverse_proxy web:8080`。全仓库搜索 `web:80` 的残留引用，除该处外没有其他配置文件引用，详见 T-124 第 7 轮记录。
- 现象原文：

```
web 已改监听 8080，`Caddyfile.prod` 已同步成 `web:8080`，但 `Caddyfile.local` 第 13 行仍是 `reverse_proxy web:80`。而 `.env.prod.example` 与 `compose.prod.yaml` 默认使用的正是 `Caddyfile.local`，所以按默认配置起栈后前端页面返回 502（API 路径正常）。
```

### BUG-016 uploads 卷已有数据且属 root 时，uid 101 写入 Permission denied（RV-02）

- 严重度：中
- 来源：CR-01 运行时验证（T-124 第 6 轮）
- 状态：已关闭
- 关闭依据：026 验收通过（2026-12-04），commit 09c1c92。
- 修复摘要：`compose.prod.yaml` 新增一次性 root 服务 `uploads-init`（`chown -R 101:101 /data/uploads`），migrate / api / worker 以 `service_completed_successfully` 依赖它；`docs/ops/deploy.md` 补充说明。Helm 路径未改，原因见 T-124 第 7 轮记录。
- 现象原文：

```
镜像只对镜像内 `/data/uploads` 做了 `chown`，Docker 仅在首次挂载**空**卷时才把该属主复制进去。已有数据且属 root 的 `uploads` 卷（例如此前以 root 运行的镜像用过的卷）在升级到 `USER 101` 后无法写入。已复现；一次性 `docker run --user 0 ... chown -R 101:101 /data/uploads` 后写入恢复。新装不受影响。
```

---

## 附：QA-06.md 中与归因相关的原文（逐字摘录，供修复时核对）

以下为 `QA-06.md` 的原文摘录，未改写，不构成对上述条目的定性。

```
- 浏览器报告结论 有发现。页面访问 60 次，5 个页面/尺寸组合有告警。平台首页 1440px 记录 404 控制台错误，企业工作台、智能体、渠道和设置的 390px 面包屑被截断。
- 已定位一处脚本过期。用户界面为「员工与席位」，脚本查找「成员」或「门户成员」。后续两个重置相关断言使用同一个未打开的页签，需结合新版入口复核。
- 「试用回答」「渠道回答」在脚本报告为通过，但输出只显示「思考中」或「正在思考」，本次未取得最终答案的证据。
- 命令 `node recheck-browser.cjs`，5 项全部通过。
- 门户设置新版入口、员工与席位的密码重置入口、平台账户菜单到个人资料、租户详情到编辑页均验证可达。平台首页复开时无 4xx 响应。
- 本轮定向检查密码重置按钮可见。独立忘记密码流程已通过，管理员触发的重置邮件和员工问答最终输出仍需新版流程复跑。
```

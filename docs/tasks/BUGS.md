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

另有 BUG-017 来自 040b 复核，见下方「040b 复核发现」一节。

2026-12-04 起，BUG-001 ～ BUG-014 已按文末「复核记录（039，2026-12-04）」逐项更新状态；状态取值：确认待修复 / 关单-脚本失效 / 关单-已被覆盖 / 存疑 / 已修复待复验。

2026-12-05 QA 栈重启后复核：BUG-001 ～ BUG-005、BUG-012 ～ BUG-014 已在真实页面实测并更新状态，见文末「复核记录（QA 栈重启后，2026-12-05）」。状态取值增补：已关闭（复验通过）。

---

## 一、页面问题（页面报告，5 条）

### BUG-001 平台首页 /platform（1440px）控制台 404

- 严重度：未定级
- 来源：QA-06（页面报告）
- 状态：已关闭（复验通过，2026-12-05）
- 复核依据（039，2026-12-04）：基线 117c912 的前端启动流程里没有 custom-domain 请求；这条 404 的请求地址没有留存：页面报告与运行日志只记了控制台文案，日志中检索不到 404。定向复核（QA-06-recheck-20261203-160231.log）复开 /platform 无 4xx，未复现；流程报告 a1_list 步骤也记过同文案 404，说明不止平台首页。缺：404 的 URL 与稳定复现步骤，需在新栈上用带请求记录的走查复跑 /platform。注意：基线之后的 T-124 改动起，App 启动会请求 /api/v1/public/custom-domain/context，非白标域名返回 404（backend/src/beework/api/custom_domains.py:233-240，代码推断，未运行验证），复跑时可能在所有页面产生同类控制台 404，需先排除。
- 043 取证与修复（2026-12-04）：用 Chrome 探针（playwright）在两个全新浏览器上下文里各打开一次 http://127.0.0.1:5173/platform，记录 console 错误对应的资源地址：第一个上下文出现 404 `/favicon.ico`，第二个没有。这与报告里 404 只出现一次吻合：/platform 是平台角色的第一个页面，流程里 a1_list 是该流程的第一步（脚本顺序推断）。frontend/index.html 与基线相同，没有图标声明，也没有 frontend/public；走查脚本只在失败请求里排除了 /favicon，没有在 console 错误里排除，所以被记成 404。基线没有 custom-domain 请求，所以基线那条 404 只能是它。修复：新增 frontend/public/favicon.svg（沿用 --forest、--mint 令牌色）并在 index.html 声明。验证：vite build 输出到 /tmp，在 5199 端口临时 preview，同一探针不再请求 /favicon.ico，/favicon.svg 返回 200 image/svg+xml；tsc 通过；eslint 未能运行（worktree 的 node_modules 是指向主仓库的软链，没有 eslint 可执行文件），未跑 docker 里的 lint。待复验：新栈上重跑 QA-06 页面走查，/platform 不应再有该条 404。注意：基线之后新增的 /api/v1/public/custom-domain/context 在非白标域名返回 404（探针已实测，每个页面都有），会在所有页面产生同类控制台 404，盖住本条复验；这不是 BUG-001 的原因，本次不修，另行处理。
- 复验（QA 栈重启后复核，2026-12-05）：QA 栈（快照 117c912 加 042/040b 两个前端补丁，补丁文件 .local/qa-regression/117c912/recheck-0512-fixes.patch）上，用 10 个全新浏览器上下文首次加载 /platform、/platform/tenants、/platform/profile、/、/assistants、/channels、/settings、/portal、/ai-portal（platform / admin / employee 三个角色），每次均无 4xx 响应、无 console error，/favicon.svg 返回 200。QA-06 页面走查整轮复跑（QA-06-20261205-143936.log）60 次页面访问、0 个发现，原 /platform 1440px 的 404 消失。范围：QA 栈跑的是 117c912 快照加补丁，不含 T-124 之后的 custom-domain 启动请求，本次只证明 favicon 404 已消失。证据：results/recheck-0512.log。
- 现象原文：

```
- **platform** `/platform` (1440px): console errors: Failed to load resource: the server responded with a status of 404 (Not Found)
```

### BUG-002 企业工作台 /（390px）面包屑被 overflow:hidden 截断

- 严重度：未定级
- 来源：QA-06（页面报告）
- 状态：已关闭（复验通过，2026-12-05）
- 修复说明：frontend/src/App.css 移动端媒体查询内，企业名加 min-width:0 + text-overflow:ellipsis，分隔符与当前页名 flex:none（当前页名 max-width:60% 并加省略号），当前页名不再被 overflow:hidden 截掉。同一条规则同时覆盖 App.tsx 与 PlatformConsole.tsx 的面包屑。验证：无头 Chrome 在 390px 宽 iframe 内对改前/改后构建各渲染一次，改前当前页名被裁（pageFullyVisible=false），改后完整可见（true）；该验证用的是估算宽度的模拟顶栏，非真实页面。待环境复验：QA 栈起来后在真实 390px 页面复看 admin_home / assistants / channels / settings 四页（BUG-003～005 此前也未单独看过截图）。
- 复核依据（039，2026-12-04）：同一根因：frontend/src/App.css 移动端媒体查询内 `.breadcrumbs { min-width: 0; overflow: hidden; white-space: nowrap }`，没有 text-overflow: ellipsis，390px 下当前页名被直接截掉。App.css 自基线 117c912 起无改动。面包屑是同一组件（App.tsx:549）。基线截图 admin_home_390.png 已核对：顶栏只剩企业名，「/ 工作台」不见。
- 复验（QA 栈重启后复核，2026-12-05）：真页面 390×844、admin 账号、/：当前页名完整显示（scrollWidth/clientWidth 工作台 33/33），页面无横向溢出；企业名「质检演示企业」被省略号压缩（可见 16px，完整需 66px）。证据：results/recheck-0512.log、results/recheck-0512/crumb_*_390.png。残留：企业名在 390px 下几乎只剩省略号，原因同 BUG-005（顶栏右侧操作区挤占宽度）。
- 现象原文：

```
- **admin** `/` (390px): text/content clipped by overflow:hidden: div.breadcrumbs
```

### BUG-003 智能体 /assistants（390px）面包屑被 overflow:hidden 截断

- 严重度：未定级
- 来源：QA-06（页面报告）
- 状态：已关闭（复验通过，2026-12-05）
- 修复说明：frontend/src/App.css 移动端媒体查询内，企业名加 min-width:0 + text-overflow:ellipsis，分隔符与当前页名 flex:none（当前页名 max-width:60% 并加省略号），当前页名不再被 overflow:hidden 截掉。同一条规则同时覆盖 App.tsx 与 PlatformConsole.tsx 的面包屑。验证：无头 Chrome 在 390px 宽 iframe 内对改前/改后构建各渲染一次，改前当前页名被裁（pageFullyVisible=false），改后完整可见（true）；该验证用的是估算宽度的模拟顶栏，非真实页面。待环境复验：QA 栈起来后在真实 390px 页面复看 admin_home / assistants / channels / settings 四页（BUG-003～005 此前也未单独看过截图）。
- 复核依据（039，2026-12-04）：同一根因：frontend/src/App.css 移动端媒体查询内 `.breadcrumbs { min-width: 0; overflow: hidden; white-space: nowrap }`，没有 text-overflow: ellipsis，390px 下当前页名被直接截掉。App.css 自基线 117c912 起无改动。面包屑是同一组件（App.tsx:549）。本页只按同一组件同一规则推断，未单独看 admin_assistants_390.png。
- 复验（QA 栈重启后复核，2026-12-05）：真页面 390×844、admin 账号、/assistants：当前页名完整显示（scrollWidth/clientWidth 智能体 33/33），页面无横向溢出；企业名「质检演示企业」被省略号压缩（可见 16px，完整需 66px）。证据：results/recheck-0512.log、results/recheck-0512/crumb_*_390.png。残留：企业名在 390px 下几乎只剩省略号，原因同 BUG-005（顶栏右侧操作区挤占宽度）。
- 现象原文：

```
- **admin** `/assistants` (390px): text/content clipped by overflow:hidden: div.breadcrumbs
```

### BUG-004 渠道 /channels（390px）面包屑被 overflow:hidden 截断

- 严重度：未定级
- 来源：QA-06（页面报告）
- 状态：已关闭（复验通过，2026-12-05）
- 修复说明：frontend/src/App.css 移动端媒体查询内，企业名加 min-width:0 + text-overflow:ellipsis，分隔符与当前页名 flex:none（当前页名 max-width:60% 并加省略号），当前页名不再被 overflow:hidden 截掉。同一条规则同时覆盖 App.tsx 与 PlatformConsole.tsx 的面包屑。验证：无头 Chrome 在 390px 宽 iframe 内对改前/改后构建各渲染一次，改前当前页名被裁（pageFullyVisible=false），改后完整可见（true）；该验证用的是估算宽度的模拟顶栏，非真实页面。待环境复验：QA 栈起来后在真实 390px 页面复看 admin_home / assistants / channels / settings 四页（BUG-003～005 此前也未单独看过截图）。
- 复核依据（039，2026-12-04）：同一根因：frontend/src/App.css 移动端媒体查询内 `.breadcrumbs { min-width: 0; overflow: hidden; white-space: nowrap }`，没有 text-overflow: ellipsis，390px 下当前页名被直接截掉。App.css 自基线 117c912 起无改动。面包屑是同一组件（App.tsx:549）。本页只按同一组件同一规则推断，未单独看 admin_channels_390.png。
- 复验（QA 栈重启后复核，2026-12-05）：真页面 390×844、admin 账号、/channels：当前页名完整显示（scrollWidth/clientWidth 渠道 22/22），页面无横向溢出；企业名「质检演示企业」被省略号压缩（可见 27px，完整需 66px）。证据：results/recheck-0512.log、results/recheck-0512/crumb_*_390.png。残留：企业名在 390px 下几乎只剩省略号，原因同 BUG-005（顶栏右侧操作区挤占宽度）。
- 现象原文：

```
- **admin** `/channels` (390px): text/content clipped by overflow:hidden: div.breadcrumbs
```

### BUG-005 设置 /settings（390px）面包屑被 overflow:hidden 截断

- 严重度：未定级
- 来源：QA-06（页面报告）
- 状态：已修复（真页面 390px 复验通过，2026-12-05）
- 修复说明：frontend/src/App.css 移动端媒体查询内，企业名加 min-width:0 + text-overflow:ellipsis，分隔符与当前页名 flex:none（当前页名 max-width:60% 并加省略号），当前页名不再被 overflow:hidden 截掉。同一条规则同时覆盖 App.tsx 与 PlatformConsole.tsx 的面包屑。验证：无头 Chrome 在 390px 宽 iframe 内对改前/改后构建各渲染一次，改前当前页名被裁（pageFullyVisible=false），改后完整可见（true）；该验证用的是估算宽度的模拟顶栏，非真实页面。待环境复验：QA 栈起来后在真实 390px 页面复看 admin_home / assistants / channels / settings 四页（BUG-003～005 此前也未单独看过截图）。
- 复核依据（039，2026-12-04）：同一根因：frontend/src/App.css 移动端媒体查询内 `.breadcrumbs { min-width: 0; overflow: hidden; white-space: nowrap }`，没有 text-overflow: ellipsis，390px 下当前页名被直接截掉。App.css 自基线 117c912 起无改动。面包屑是同一组件（App.tsx:549）。本页只按同一组件同一规则推断，未单独看 admin_settings_390.png。
- 复验（QA 栈重启后复核，2026-12-05）：真页面 390×844、admin 账号、/settings：当前页名「模型与环境」需 55px，实得 44px，被省略号截断（scrollWidth 55 > clientWidth 44），企业名只剩 5px。顶栏实测：.topbar-actions 占 285px，.breadcrumbs 容器只剩 73px，8d7feef 的 .breadcrumbs strong { max-width: 60% } 按 73px 取 44px，当前页名超过约 4 个汉字就装不下；042 当时用估算宽度的模拟顶栏验证，没覆盖这种情形。证据：results/recheck-0512.log、results/measure-0512.log、results/recheck-0512/crumb_settings_390.png。本单不修，修复另派单。注意：walkthrough.mjs:65 的截断检测排除了 text-overflow: ellipsis，整轮复跑 0 发现不能作为本条通过的证据。
- 修复（task/fix-bug-005，2026-12-05）：根因是 042 的 `.breadcrumbs strong { max-width: 60% }` 按容器 73px 取 44px，而「模型与环境」需 55px；加上分隔符 4px 和两处 10px 间距，页名自身就要 79px，比容器 73px 还大，单改 max-width 不够。frontend/src/App.css 移动端媒体查询内：`.breadcrumbs strong` 的 max-width 60% 改为 100%，`.breadcrumbs` 加 gap: 6px，`.topbar-actions` 的 gap 8px 改为 6px。页名仍优先保留，企业名先让出宽度。同一规则也覆盖 PlatformConsole.tsx 的面包屑。
- 复验（task/fix-bug-005，2026-12-05）：QA 栈 API（快照 117c912）加本分支前端代码（主机临时 vite，端口 15174，已停），390×844、admin 账号、真页面。/settings：当前页名「模型与环境」scrollWidth/clientWidth 55/55，完整显示（修前 55/44）；.breadcrumbs 77px（修前 73px），.topbar-actions 281px（修前 285px）；无页面横向溢出，顶栏无内部溢出。/：工作台 33/33；/assistants：智能体 33/33；/channels：渠道 22/22，均完整。企业名「质检演示企业」完整需 66px，四页可见宽度 28/28/39/6px，/settings 上仍只剩约 6px 省略号（修前 5px）。这是 BUG-002～004 记的同一残留：顶栏右侧操作区过宽，本单不处理。测量脚本沿用 070 的 measure-0512.cjs 指标，证据 /tmp/bug005-shots/crumb_*_390.png（不入库）。walkthrough.mjs 的截断检测仍排除 text-overflow: ellipsis，没有重跑整轮走查。

- 现象原文：

```
- **admin** `/settings` (390px): text/content clipped by overflow:hidden: div.breadcrumbs
```

---

## 二、失败的流程步骤（流程报告，9 条）

### BUG-006 设置与门户管理：门户管理员成员页找不到重置密码按钮

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：关单-脚本失效
- 复核依据（039，2026-12-04）：脚本在 /ai-portal 找名称含「成员」的 tab，或名为「门户成员」的按钮；该页签自 1d3136f（2026-11-30，早于基线 117c912）起叫「员工与席位」（portal.json tabs.members），两个选择器都落空，4000ms 超时与报告一致。按钮本身仍在：frontend/src/pages/portal-admin/MembersPanel.tsx:217「重置密码」；定向复核第 2 项（经「员工与席位」页签）通过。
- 现象原文：

```
- ❌ **设置与门户管理** › portal admin: members tab has a reset-password button — locator.click: Timeout 4000ms exceeded. · `e2_portal_members.png`
```

### BUG-007 设置与门户管理：发送重置邮件无确认

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：关单-脚本失效
- 复核依据（039，2026-12-04）：承接 BUG-006：上一步没进入「员工与席位」，页面仍在默认的「门户设置」页签，「重置密码」按钮不存在，click 走默认 30000ms 超时。产品侧：MembersPanel.tsx:86 发送成功后渲染 p.assistants-notice[role=status]「已向 {email} 发送重置密码邮件」，与脚本选择器 /已向/ 匹配；后端 POST /portal/seats/members/{id}/password-reset 有 backend/tests/test_password_reset.py 覆盖（含审计）。未做：浏览器里真实点击一次（QA-06.md 也写明需新版流程复跑），脚本改后应复跑。
- 现象原文：

```
- ❌ **设置与门户管理** › sending the reset mail confirms it — locator.click: Timeout 30000ms exceeded. · `e3_reset_sent.png`
```

### BUG-008 设置与门户管理：门户设置中找不到默认智能体选择

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：关单-脚本失效
- 复核依据（039，2026-12-04）：脚本等待文案「默认智能体」。该下拉在 bc7a435（T-183，2026-11-30，早于基线）整合门户设置时移出：门户设置现为「门户默认助手」「门户体验」两个分区（PortalSettingsPanel.tsx），SettingsPanel.tsx 保存时已排除 default_assistant_id；仅入口模式为兼容模式（legacy_assistant）时，BuiltinAgentPanel.tsx:59 才显示「兼容模式智能体」下拉。settings.brand.defaultAgent 文案仍留在 portal.json，前端未检索到引用（遗留，非本单）。定向复核第 1 项（新版入口两个页签）通过。
- 现象原文：

```
- ❌ **设置与门户管理** › portal settings: default agent select exists — locator.waitFor: Timeout 6000ms exceeded. · `e4_portal_settings.png`
```

### BUG-009 平台后台：租户编辑对话框未能打开

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：关单-脚本失效
- 复核依据（039，2026-12-04）：脚本在租户行里找「编辑」按钮并等对话框；现在租户列表的「编辑」是链接（PlatformTenantsPage.tsx:366，Link 到 /platform/tenants/:id/edit），编辑是独立页面 TenantEditPage（随 0e0ada7 T-100 引入，早于基线），不是对话框，getByRole(button) 找不到，6000ms 超时与报告一致。按钮改链接的具体提交未逐一追溯。定向复核第 4 项（详情页「编辑租户」→ /edit）通过。
- 现象原文：

```
- ❌ **平台后台** › tenants: edit dialog opens and shows the admin fields — locator.click: Timeout 6000ms exceeded. · `p1_tenant_edit.png`
```

### BUG-010 平台后台：租户编辑对话框尺寸检查超时

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：关单-脚本失效
- 复核依据（039，2026-12-04）：依附 BUG-009：对话框从未打开，[role=dialog] 的 boundingBox 等满 30000ms。编辑现为整页，不再有「对话框是否装得下窗口」这个检查对象；若仍要检查 1440×900 下编辑页布局，需另写页面级用例。
- 现象原文：

```
- ❌ **平台后台** › the edit dialog fits the window — locator.boundingBox: Timeout 30000ms exceeded.
```

### BUG-011 平台后台：头像进入账户页失败

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：关单-脚本失效
- 复核依据（039，2026-12-04）：脚本点 a.profile-button；现在账户入口是 frontend/src/components/ProfileMenu.tsx 的 details 里 summary.profile-button（aria-label=账户菜单），要先展开，菜单里的 Link 才通往个人资料页，a.profile-button 匹配不到（4000ms 超时）。该组件自 b057ad3（2026-11-23，T-009）起如此，早于基线。定向复核第 3 项（getByLabel 账户菜单 → a[href=/platform/profile]）通过。
- 现象原文：

```
- ❌ **平台后台** › account page opens from the avatar — locator.click: Timeout 4000ms exceeded. · `p5_profile.png`
```

### BUG-012 员工门户：首页未出现「默认问答」与问题

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：关单-脚本失效（2026-12-05 实测）
- 复核依据（039，2026-12-04）：脚本等 .portal-suggestions button；该区域只在 portal.config.default_agent_questions 非空时渲染（PortalChat.tsx:451）。基线运行的页面文本 employee_portal.txt 显示员工首页没有推荐问题，也没有「默认问答」字样。代码侧的可能原因：T-183（bc7a435，早于基线）之后，默认问答入口模式为「内置」时，问题取内置智能体配置的 suggested_questions（backend/src/beework/api/portal.py:305-310）；夹具通过 default_assistant_id 指向「客服助手」并写 suggested_items，只有入口模式为 legacy_assistant 时才会被读取，而 seed_qa_data.py 没有设置该模式。这是代码推断，不能确认：没有 QA 租户的 /portal/me/config 返回值与入口模式，无法区分夹具与现状脱节、还是产品缺陷（例如旧的默认智能体设置被静默忽略）。缺：在新栈上取 /portal/me/config 的 has_default_agent、default_agent_questions 与入口模式。
- 043 补证（2026-12-04）：QA 栈（15173）当前没有运行，主栈不能碰，所以仍没有 QA 租户的 /portal/me/config 实测值。代码层新增三点：(1) scripts/seed_qa_data.py 只用 PUT /portal/settings 设置 default_assistant_id，没有再调用 /portal/agent 切到 legacy_assistant 并发布；backend/tests/test_portal_chat.py 的 set_default_agent 在同样的 PUT 之后还要切模式并发布，之后才断言 has_default_agent 和 default_agent_questions。(2) legacy_mode 只由迁移 0091 给迁移时已有 default_assistant_id 的租户回填；QA 租户的设置是迁移之后由夹具写入的，effective() 会落到 builtin，问题取内置配置的 suggested_questions，默认是空列表，PortalChat 在问题为空时不渲染 .portal-suggestions（PortalChat.tsx:451）。(3) 门户前端未检索到 t(defaultAgent)（文案「默认问答」）的使用点，脚本实际只等 .portal-suggestions button。这条链路与夹具过期一致，但仍是代码推断；另外「旧的默认智能体设置在内置模式下不生效」是否算产品缺陷，T-183 规格写的是「指定智能体选择保留为兼容引用，模式切换须发布」，倾向于设计如此，需要产品侧确认。缺：新栈上 GET /portal/me/config 的 has_default_agent、default_agent_questions 与入口模式；取到后若是 builtin 且问题为空，即可改判关单-脚本失效（夹具补切 legacy_assistant 并发布，或在内置配置里设推荐问题后复跑）。
- 复验（QA 栈重启后复核，2026-12-05）：QA 栈实测：员工 GET /portal/me/config 返回 has_default_agent=true、default_agent_questions=[]；管理员 GET /portal/agent 的 effective.mode=builtin、suggested_questions=[]、legacy_assistant_id 指向「客服助手」；GET /portal/settings 的 default_assistant_id 仍指向「客服助手」。即夹具只用 PUT /portal/settings 写了 default_assistant_id，租户处于 builtin，兼容智能体的 suggested_items 不会生效，员工首页 .portal-suggestions 按钮为 0 个，与 043 的代码推断一致。T-183 规格存量兼容条写明新租户及未设置的旧租户进入 builtin、旧字段只作存量兼容，按规格判设计如此，不是产品缺陷；产品侧若有不同意见再重开。QA-06 整轮复跑（QA-06-20261205-143936.log）该步骤同样失败、原因相同。待办（另派单）：flows.mjs 改走应用卡片入口，或夹具在内置配置里发布推荐问题；seed_qa_data.py 同步。证据：results/recheck-0512.log。
- 现象原文：

```
- ❌ **员工门户** › home offers “默认问答” and questions — locator.waitFor: Timeout 8000ms exceeded.
```

### BUG-013 员工门户：点击问题未发起会话与回答

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：关单-脚本失效（2026-12-05 实测）
- 复核依据（039，2026-12-04）：直接原因是 BUG-012：没有推荐问题按钮可点，click 走默认 30000ms 超时。但「点问题 → 建会话 → 得到最终回答」这条产品链路本次从未跑到：脚本还断言回答含夹具模型的「固定回答」；QA-06.md 也记录员工问答最终输出没有证据（只见「思考中」）。缺：在新栈上用真实推荐问题（先在内置智能体配置并发布推荐问题，或从应用卡片进入）跑一次，拿到最终回答与会话落库的证据。
- 043 补证（2026-12-04）：结论不变。直接原因仍是 BUG-012（没有推荐问题按钮）；脚本断言的「固定回答」依赖夹具模型的 mock_response，会话建立与最终回答这条链路仍然没有运行证据。缺项同 BUG-012，另需新栈上真实点一次推荐问题并取到最终回答。
- 复验（QA 栈重启后复核，2026-12-05）：直接原因同 BUG-012（没有推荐问题按钮可点）。产品链路本次实测通过：员工从首页「客服助手」应用卡片进入，输入「怎么申请退货？」回车，POST /api/v1/portal/me/chat 返回 200，URL 跳到 /portal/c/<会话 id>，页面出现夹具固定回答「您好，这是演示环境里的固定回答，用来检查页面和流程。」，无「思考中」残留。脚本入口（推荐问题按钮）需改为应用卡片。证据：results/chain-0512.log、results/recheck-0512/employee_chain_after_answer.png。
- 现象原文：

```
- ❌ **员工门户** › clicking a question starts a conversation with an answer — locator.click: Timeout 30000ms exceeded. · `f1_portal_answer.png`
```

### BUG-014 员工门户：会话未出现在侧边栏

- 严重度：未定级
- 来源：QA-06（流程报告）
- 状态：关单-脚本失效（2026-12-05 实测）
- 复核依据（039，2026-12-04）：依附 BUG-013：会话没有创建，脚本在页面文本里找「怎么申请退货|最近」，QA 页面文本侧栏只有「暂无对话」，与「没有会话」一致，不能当作侧栏漏显的证据。但侧栏列表的渲染本身没读代码，也没有「有会话时」的证据。缺：BUG-013 补跑成功后，看同一会话是否出现在侧栏。
- 043 补证（2026-12-04）：已读侧栏渲染（frontend/src/portal/PortalApp.tsx:155）：所有分组都为空时显示「暂无对话」，否则按分组渲染会话，逻辑上没有看到漏显路径；但这只是读代码，没有「有会话时」的实际页面证据。缺项同 BUG-013：BUG-013 补跑成功后，核对同一会话是否出现在侧栏。
- 复验（QA 栈重启后复核，2026-12-05）：依附 BUG-013。实测：提问前侧边栏为「暂无对话」；回答出现后侧边栏「今天」下出现「怎么申请退货？」，重新加载 /portal 后仍在，会话已落库。脚本断言（/怎么申请退货|最近/）在会话存在时可满足，失败只因上一步没有建会话。证据：results/chain-0512.log、results/recheck-0512/employee_chain_after_reload.png。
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

## 040b 复核发现（1 条）

### BUG-017 普通域名打开前端页面时白标上下文请求返回 404

- 严重度：未定级
- 来源：040b 复核发现
- 状态：已修复待验收
- 现象：在普通域名首次打开或刷新页面，`GET /api/v1/public/custom-domain/context` 返回 404，浏览器记录资源加载错误。
- 修复（088c-r5）：`App.tsx` 初始化时调用 `hostTenantId()` 探测白标域名。后端在没有生效绑定时返回 `200` 和 JSON `null`，前端沿用已有的空上下文解析，域名归属继续由服务端判定。
- 验证：FastAPI 路由回归测试在修复前实测普通域名和待验证域名均返回 404。修复后自定义域名与部署定向测试共 39 项通过，覆盖上述两种空上下文、已生效白标域名和证书校验接口。前端 `tsc`、lint 和 build 通过。沙箱无法访问 Docker，未运行 PostgreSQL 全量检查。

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

---

## 复核记录（039，2026-12-04）

- 方法：只做代码检查，加已有的定向复核证据（QA-06-recheck-20261203-160231.log，recheck-browser.cjs 5 项全过）和基线运行产物（页面/流程报告、页面文本、截图）；QA 栈已停，未重启，没有跑浏览器。
- 代码版本：main 755dfa8（相对 34b4fe1 仅 README.md 与 T-124 任务文档两处文档变更）。基线 117c912 之后的前端改动（T-124：App.tsx、PlatformConsole.tsx、api.ts、设置页等）不涉及 App.css、portal/、portal-admin/、ProfileMenu、PlatformTenantsPage。
- 计数（14 项）：确认待修复 4（BUG-002～005）；关单-脚本失效 6（BUG-006～011）；关单-已被覆盖 0；存疑 4（BUG-001、012、013、014）。

逐项结论：

- BUG-001 存疑。404 请求地址没留存，定向复核未复现；缺 404 的 URL 与复现步骤，且基线之后的 custom-domain/context 的 404 会干扰复跑。
- BUG-002 确认待修复。移动端 .breadcrumbs 的 overflow:hidden 且无省略号，当前页名被截；App.css 基线后无改动，截图已核对。
- BUG-003 确认待修复。同一组件同一规则，按代码推断。
- BUG-004 确认待修复。同一组件同一规则，按代码推断。
- BUG-005 确认待修复。同一组件同一规则，按代码推断。
- BUG-006 关单-脚本失效。页签已改名「员工与席位」（1d3136f，早于基线），脚本找「成员」；定向复核已证按钮可达。
- BUG-007 关单-脚本失效。承接 BUG-006；产品侧提示框与后端有代码和测试支撑，但浏览器真实点击未复跑。
- BUG-008 关单-脚本失效。「默认智能体」下拉在 T-183（bc7a435，早于基线）已移出，新入口是「门户默认助手」页签。
- BUG-009 关单-脚本失效。租户「编辑」现为链接加整页，不是按钮加对话框；定向复核已证可达。
- BUG-010 关单-脚本失效。依附 BUG-009，对话框不再存在。
- BUG-011 关单-脚本失效。账户入口是 summary.profile-button 加展开菜单，不是 a.profile-button；定向复核已证可达。
- BUG-012 存疑。首页没有推荐问题，疑为夹具设的 default_assistant_id 在内置模式下不再产生问题（代码推断）；缺 /portal/me/config 的实际返回，无法区分夹具脱节与产品缺陷。
- BUG-013 存疑。直接原因是 BUG-012，但点问题到最终回答的链路从未跑到；缺新栈上的一次真实问答证据。
- BUG-014 存疑。依附 BUG-013，侧栏渲染未验证；缺有会话时的侧栏证据。

附带发现（未立项，需要时另行决定）：

- 基线之后的 T-124 改动起，App 启动会请求 custom-domain/context，非白标域名返回 404（custom_domains.py:233-240）。浏览器会把它记成控制台 Failed to load resource，复跑页面走查时可能每页都出现，会掩盖 BUG-001。代码推断，未运行验证。
- PlatformConsole.tsx:167 的面包屑用同一个 .breadcrumbs 类，390px 下可能同样被截；QA 未报，未验证。
- 截图 admin_home_390.png 中，顶栏的头像「QA」叠在「工作台」入口文字上；QA 脚本没报，没读对应代码，是否另立条目待定。
- 需要改的脚本与夹具（不在本单）：flows.mjs 的 e2/e3/e4/p1/p5/f1 步骤，以及 seed_qa_data.py 设置默认问答的方式；改完后复跑，才能给 BUG-007、012、013、014 下结论。

## 复核记录（QA 栈重启后，2026-12-05）

- 环境：QA 栈 beework-qa-117c912（端口 15173 / 18123），数据卷沿用。栈源码是 117c912 的纯快照，不含 042/040b 修复，所以复核前把 8d7feef、5f086e0 的前端补丁打进快照（补丁 .local/qa-regression/117c912/recheck-0512-fixes.patch，原文件备份在 recheck-0512-backup/），复核后已还原。复核时主栈 5173 为 200，未改动主栈。
- 方法：Chrome（Playwright）在真页面实测，脚本 recheck-0512.cjs、measure-0512.cjs、chain-0512.cjs；另整轮复跑 QA-06（QA-06-20261205-143936.log）。证据在 .local/qa-regression/117c912/results/（不入库）。
- 计数（14 项）：已关闭 4（BUG-001 ～ 004）；确认待修复 1（BUG-005）；关单-脚本失效 9（BUG-006 ～ 014）；存疑 0。
- 逐项：
  - BUG-001 已关闭：10 次首次加载无 4xx，/favicon.svg 200，整轮复跑 60 次页面访问 0 发现。
  - BUG-002 ～ 004 已关闭：390px 真页面当前页名完整可见。
  - BUG-005 确认待修复：042 修复不完整，/settings 当前页名仍被截（55px 需求、44px 可用）；修复另派单。
  - BUG-006 ～ 011：整轮复跑同样的 6 个步骤再次失败，与原关单依据（脚本过期）一致，状态不变。
  - BUG-012 ～ 014 关单-脚本失效：见各条；入口模式 builtin 且推荐问题为空，经应用卡片的问答链路与侧边栏实测通过。
- 复验口径说明：walkthrough.mjs:65 的截断检测排除 text-overflow: ellipsis，所以它对 042 这类「用省略号压缩」的修复报 0 发现不可靠，BUG-002 ～ 005 以本次实测的元素宽度为准。
- 待办（不在本单）：flows.mjs 的 e2/e3/e4/p1/p5/f1 步骤与 seed_qa_data.py 的默认问答设置需改版后复跑；BUG-005 修复；改后用真实页面（含 /settings 这类长页名）复验。
- 数据副作用：QA 员工新增一条会话「怎么申请退货？」；QA-06 整轮复跑结束时已重跑 seed 恢复员工密码。

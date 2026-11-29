# T-182 路由真实链路验收与时序稳定性复核

**版本**：V0.1　**依赖**：T-168　**状态**：阻塞　**负责人**：Codex

**来源**：2026-11-25 用户决定先合入 T-168 分类等待预算与重试代码，将剩余三项工作单列后续任务。参考演进 PRD 23.6、`architecture-runtime-v2.md` 及 T-168 的真实引擎未通过记录。本任务建立时三项均未完成，不继承代码自测的“通过”结论。

## 目标

验证真实模型下的路由效果与路径 A 追踪，并解释、解决已观察到的时序测试不稳定。T-168 的代码已合入不代表本任务验收通过。

## 子任务一：真实 JEV 路由评测复跑

- 在包含分类预算与重试修复的 main 上，使用已配置的真实模型，经 LiteLLM 复跑原有 3 条标注路由用例；保存提交号、模型、环境、草稿/版本、用例快照及实际评测结果。
- 核对默认总预算 15 秒、单次最多 12 秒、可重试失败最多重试一次，以及失败回落 L3 并计入误路由的行为；不靠假分类器替代效果验收。
- 验收：该基准集路径准确率达到既定 95% 门槛；核对实际预测、混淆矩阵、校准表与发布检查结果。不达标时记录失败类型并修复或提出明确后续决定，不能标为通过。
- 保持既有门禁口径：默认告警，启用强制路由评测时才阻止发布；本任务不自行修改产品规则或放宽门槛。

## 子任务二：真实路径 A 与 Langfuse 追踪

- 触发一次真实模型分类后直达能力的对话，真实执行目标能力；不得用人工插入的 Run、合成 observation 或旧 `oc.route` trace 代替。
- 对照 BeeWork 运行记录、追踪详情页及 Langfuse 原始 observations：确认 route 版本 2 / path A、目标能力与调用链一致，并核对 `oc.l2.recall`、`oc.l2.classify`、适用时的 `oc.l2.slots`、`oc.path.a.<能力名>` 和 `oc.tool.<注册标识>` 的顺序与关联。字段不适用时说明原因。
- 验收：保存 run / trace 标识、页面截图及脱敏观察记录；用户原文和参数值遵守既有追踪隐私规则。

## 子任务三：时限断言失败与负载影响复核

- 复核 `test_api_spec` 的“5 秒内拒绝无限展开”断言：此前全量 1898 项中该项在高负载下耗时 6.63 秒失败，单跑模块 24 项通过。记录宿主机负载、并发条件、耗时和重复结果，区分实现退化与调度抖动。
- 同时记录分类预算在正常负载和高负载下的实际返回时间、尝试次数及后台调用状态，解释已记录的超预算现象；必要时修复实现或测试隔离，不以直接上调阈值代替诊断。
- 验收：形成可复核的原因与处理记录；需要的修复通过针对性回归，并在可控负载下完成迁移/schema check及全量后端回归，无失败。若外部条件仍不可控，明确阻塞而不是将其算作通过。

## 完成标准

- [x] 真实 JEV 基准集达到既定门槛，评测与门禁证据齐全。
- [ ] 真实路径 A 在 BeeWork 与 Langfuse 中对应一致，新 span 命名与顺序已核对。
- [x] 时序失败原因已复核并处理，正常/高负载记录及最终回归结果齐全。
- [ ] 更新本任务完成记录、看板与 development-status，说明真实第三方连接情况和遗留问题。

## 不在范围

不新增路由算法、不更换知识引擎、不改变发布门禁产品规则；无需为本任务重复开发 T-168 已合入的功能。

## 接手核实记录（2026-11-29，进行中）

- 独立工作树 local-artifacts/beework-t182，分支 task/T-182-real-chain，main 基线 683a27d。保留 T-183 未提交文档及另一个工作树只改勾选的记录，不将其当成完成证据。
- 85 项 API spec / 意图分类 / 运行时回归通过（22.206s）。原始 5 秒无限引用展开断言在正常与 4 个 CPU 压力进程下各重复 5 次，全部通过；正常 0.1602–0.2647s，压力 0.1671–0.2672s。没有上调阈值，测量脚本 scripts/qa/t182_timing.py。
- 找到已有任务专用评测 1925f4af-b265-4418-82af-087c677dddee，其实际快照为 4 条用例（3 个能力 + 1 个 L3），不是文档声称的 3 条。以相同快照从当前 main 代码经真实 LiteLLM 重新执行，评测 3b7893cd-dcd0-4fc7-8ad1-71a75dc93827，4/4，route_accuracy=100%，95% gate=ok；用时分别 3376/1053/900/837ms。保留快照差异，不以 mock 替代。
- 真实历史运行 18a2e6b6-3220-4e42-b4c8-ce20e40131f0：route version=2、path=A、source=classifier、executed=true，目标情绪识别。独立回读 Langfuse trace ac000449d438f838ec5159969d541500，18 个 observations；recall → classify → slots → path.a.情绪识别 → tool.skill 的时间顺序和父子关联吻合。尚需页面截图及本轮新触发真实能力运行，不把历史回读算成全部完成。
- 仍在进行：分类预算正常/压力实际调用与后台状态对照；最终独立库迁移/check/全量；页面追踪截图及新运行。任务保持开发中，尚未验收通过。

### 本轮新增真实验证

- 分类模型：DeepSeek 4 Flash（验收），6414ad93-eccd-48f3-a0d9-dae79ab88669，既有任务配置；总预算 15 秒，阈值 0.7、margin 0.15，不放宽路由门禁。真实评测 4 条均正确，延迟见前文；结构化混淆矩阵、校准及 gate 保存于 docs/qa/t182-2026-11-29/real-evaluation.json。
- 本轮经正常 create_debug_run 创建、execute_run 执行的真实运行 198c7e36-1e93-4fc2-af4c-85d5b323cb2f succeeded，path A / classifier / executed=true，分类 1372ms；trace 41a3da3134497a487c77fea7f162e808。独立延迟回读 18 个 observations，核对 recall → classify → slots → path.a.情绪识别 → tool.skill 时间顺序及 tool 的父 observation 为 path.a；证据 real-path-a.json / path-a-observations.json。未插入合成 Run 或 observation。凭据仅用 0600 临时文件注入专属进程，已删除。
- 合成慢调用诊断（不冒充真实 JEV 效果）：正常 / 四进程压力在 15.00499s / 15.00902s 返回 timeout，两次尝试，返回时两个后台 invoke 仍在运行，32.39266s / 32.39984s 均结束；说明线程等待预算不等于终止已发出的供应商请求。没有增加第三次调用，没有提高时间阈值。原始记录 classifier-budget.json，spec-timing.json 的 loadavg 是 Docker VM 负载；同轮宿主机观测 loadavg=11.60/7.96/6.93，不能把两者混为一谈。
- Docker 全量迁移/check/降级再升级已过，测试部分因耗时切换到独立本机锁定依赖环境，原日志保留且不宣称该中断轮次通过；本机 beework_t182_native 从头重跑进行中。
- 页面截图仍待完成：本机 Chrome 连续报告用户操作冲突，随后自动审批因当前仍为任务外 X 页面拒绝读取。已请求切到指定追踪页；不将 API observations 核验冒充页面验收。

### 全量发现的稳定性问题与修复

- main 基线完整迁移 / check / 降级再升级通过，完整 1940 项运行 861.684s，1 error：WorkerMetricTests 请求 /other 时 Connection reset by peer；原 5 秒用例通过。该错误单跑 WorkerMetricTests 也复现，不归因于随机调度后直接略过。
- 定位：Worker _MetricsHandler 的空 404/401 响应没有 Content-Length，客户端继续按关闭连接读取空正文，macOS 原生环境可报 TCP reset。补 Content-Length: 0，保留状态码及鉴权行为；新增连续十次 404 请求的长度 / 空正文断言。可观测性 23 项通过（2.078s）；Ruff 全后端及 4 个验收脚本通过。修复后 beework_t182_final 正从头完整回归，不把失败轮次写成成功。
- 浏览器：用户授权后，在 Langfuse 实际打开本轮 trace 的路径 A 详情，确认树中 recall / classify / slots / path.a.情绪识别 / tool.skill，截图已在会话工具结果保存。BeeWork 页面默认 Acme 账号无任务租户运行，已确认正确账号是 qa-admin@example.com；切换过程中工具的 AX 树与截图出现不同 Chrome 窗口，停止输入以避免误输密码。BeeWork 页面目视对应尚待补验，不用 API 结果冒充。

## 本轮交付记录（2026-11-29）

- 修复文件：`backend/src/beework/worker/runner.py`；空 404 / 401 明确 Content-Length: 0。`backend/tests/test_observability.py` 对两种响应各连续请求十次，检查长度与空正文；23 项可观测性测试通过（3.709s）。无迁移或新增业务接口。
- 最终独立库 beework_t182_final：升级、schema check、降级至 base、再升级全部通过；完整后端 **1940 项通过，1213.251s**。保留此前 1 error 失败记录，不覆盖。前端 tsc / lint / i18n / build 通过；后端及五个验收脚本 Ruff 通过。
- 最后追加真实网关正常 / 四进程压力观测：供应商连接错误，分别 6.2662 / 6.4296s 返回 error；均两次尝试、两次真实调用，返回及等待后活动调用均为 0。证据 `real-classifier-budget.json`；这是失败重试观测，不代表该轮分类成功，不覆盖此前真实 4/4 评测和路径 A 成功结果。
- BeeWork 追踪详情 API 200，与本轮 run / trace / path A 对应，公开展示状态 slow、底层运行 succeeded；脱敏证据 `beework-trace-detail.json`。Langfuse 树截图在本会话工具结果中，尚无仓库 PNG 文件。

## 问题 / 阻塞

- BeeWork 追踪详情页的目视对照与截图未完成。用户已授权；浏览器控制先出现 AX / 截图窗口错配，最后重连明确返回 `The browser access host is unavailable`。不把 API 回读冒充页面验收；恢复任务页面控制后补齐。
- 本轮追加真实压力观测遇到供应商连接失败，真实成功调用在压力下的表现尚未补齐。保留错误观测，网络恢复后重新执行 `scripts/qa/t182_real_budget.py`。
- 因上述外部条件，任务标记阻塞，未宣称全部验收通过；不合入 main，不推送。无密钥或 .env 修改。

### 网关必检结果

- `check_gateway_e2e.py` 的模型同步、平台 / 租户凭证权限、禁用模型撤权均通过；生命周期部分失败：脚本期待暂停返回 202 / 二次审批，本地当前规则实际返回 200 并暂停。因此该必检整体未通过，不扩大本任务修改生命周期产品规则。
- 已立即通过正常 lifecycle restore 恢复 Acme 测试租户，返回 200 / active，重新登录 200、网关 key 200；核对并清理临时模型配置。该失败也列为待开发负责人确认项，不能记作全部门禁通过。

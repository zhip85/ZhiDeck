# 143b main 全量回归诊断

诊断日期为 2026-12-10。分析与定向运行基于原回归的 `main` 提交 `f4c7f9cd`，使用原回归的独立克隆和 Python 3.12 / pytest 8.4.2 环境。诊断文档从当前本地 `main` 的 `aff5fc7` 建立独立工作树提交，原工作树正在处理合并冲突。实际运行限于单个测试类、三个邮件节点和一个 PostgreSQL 测试节点，未重跑全量、改源码、连接数据库或改动服务与 Docker volume。

原始证据见同次回归的 [结果](~/scripts/dispatch/done/30-143b-main-fullrun-codex.result)、[调度日志](~/scripts/dispatch/done/30-143b-main-fullrun-codex.log)、[pytest 日志](local-artifacts/beework-143b-pytest.log)、[JUnit XML](local-artifacts/beework-143b-pytest.xml) 和 [unittest 日志](local-artifacts/beework-143b-history.log)。源码行号以 `f4c7f9cd` 为准。

## 1. 意图分类超时重试

**定性**为测试时序缺陷，已复现能触发相同断言的机制。原运行没有记录该失败的线程调度时间，无法确认当时的具体调度顺序。另有一个可独立验证的产品风险，即 Future 的等待超时并不能严格拒收逾期完成的结果。

- 原回归栈在 `backend/tests/test_intent_engine.py:209` 的 `ClassifierBudgetTests.test_a_timeout_is_retried_with_the_budget_that_is_left`。断言比较 `(result.failure, result.attempts, calls)`，实际为 `(None, 1, 1)`，期望为 `(None, 2, 2)`。第一次调用返回了可用结果，所以循环直接成功退出。同次 `unittest` 的该用例通过。
- `ScriptedLLM.invoke` 首次真实睡眠 300 ms，再正常返回 JSON。测试将单次等待上限设为 200 ms，总预算设为 1 s，最小重试预算设为 50 ms，退避设为 0。它依赖超时等待线程先于模型线程完成结果检查。`backend/src/beework/runtime/intent.py:249` 的 `LlmJsonClassifier.classify` 每轮按剩余预算调用 `_attempt`。`_attempt` 使用 `Future.result(timeout=…)`，超时异常会标为可重试。若等待线程超时后检查 Future 状态前，模型线程已将结果标为完成，`Future.result` 会返回结果。`_attempt` 也没有用完成时间再校验截止时间。
- 无注入运行 `python -m pytest -q --tb=short tests/test_intent_engine.py::ClassifierBudgetTests`，**7 项通过**。进程内探针在真实 Future 的条件等待 200 ms 超时后，暂缓等待线程继续检查直到模型 Future 完成。等待线程约在 335 ms 检查状态，原测试原样报出 `(None, 1, 1) != (None, 2, 2)`。另外显式让假模型第一次抛出 `TimeoutError`，实测成功重试，得到 `(None, 2, 2)`。以虚拟时钟推进一次 200 ms 超时、总预算 320 ms 的探针记录到第二次等待上限 120 ms，两次失败以 `timeout` 返回。探针只在进程内注入时序，原失败未自然重现。
- **修复方案**。在 `backend/tests/test_intent_engine.py::ClassifierBudgetTests` 中，把重试策略和线程等待的验证分开。重试用例显式触发首个超时并断言尝试次数、调用次数与成功结果。如果要保留 `_attempt` 对 Future 等待超时的覆盖，可用受控 Future 抛出 `FutureTimeout`。用独立的虚拟单调时钟覆盖第二次等待被剩余预算截短、两次超时和预算耗尽不重试。现有“两次超时”用例以 1 s 总预算和两个 200 ms 尝试运行，现有断言本身无法证明第二次被剩余预算截短。
- T-168 写明单次上限和总预算。若按这项契约同时加固产品代码，在 `runtime/intent.py::LlmJsonClassifier._attempt` 用单调时钟设定单次截止时间，由 worker 记录结果完成时间，结果迟到时把它转为可重试超时。在 `classify` 中校验总截止时间，仍按剩余预算及最小重试窗口决定是否再调用。用受控时钟分别测试截止前完成但等待线程晚醒、单次截止后返回且仍可重试、总截止后返回。这样可拒收超期结果，线程调度延迟和正在运行的同步模型调用仍需分别处理。
- **复验**。在 `backend/` 跑 `python -m pytest -q tests/test_intent_engine.py tests/test_intent_runtime.py tests/test_intent_config.py`，包含上述确定性用例。若调整生产预算逻辑，再跑 `tests/test_evaluations.py` 的路由评测回归，确认运行时和评测共享的预算与重试语义。生产口径见 [T-168](T-168-trace-and-routing-eval.md)。

## 2. 邮件测试的三项 setup 错误

**定性**为测试文件的缩进和收集错误。三项都在进入测试体前失败，因此这三项结果本身无法判断产品行为。

| `backend/tests/test_mail.py` | pytest 报错 |
| --- | --- |
| L520 `test_the_platform_jobs_api_never_returns_the_sealed_mail_payload` | `fixture 'self' not found` |
| L531 `test_a_tenant_waiting_for_its_admin_can_be_edited_and_says_why_admin_edits_wait` | `fixture 'self' not found` |
| L542 `test_the_request_itself_refuses_both_or_neither_of_password_and_invitation` | `fixture 'self' not found` |

- 三个 `def` 都被放在 L516 屏蔽从 `AssistantTests` 继承的测试的模块级 `for` 循环内。`for` 不创建作用域，所以它们成了带 `self` 参数的模块级函数。pytest 将该参数解析成 fixture，而 `unittest` 只在测试类中发现方法，三个测试于是被遗漏。调用 unittest loader 的 `getTestCaseNames(PlatformTenantInvitationTests)` 验证了这一点，三个名字在模块上都存在，在类的收集结果中都不存在。
- 被测入口依次为 `backend/src/beework/api/jobs.py::list_jobs`（基线通过 `schemas/jobs.py::JobResponse.hide_sealed_payload` 隐去 sealed 字段）、`api/platform_tenants.py::update_tenant`（未接受邀请时仍可更新企业资料，编辑管理员返回 409），以及 `api/platform_tenants.py::create_tenant` 的 `schemas/__init__.py::CreateTenantRequest.password_or_invitation`（两种方式同时启用或均未启用时返回 422）。
- **定向复现**。在 `backend/` 对 `tests/test_mail.py` 的上述三个模块级节点逐一指定 node ID，用同一次 pytest 调用得到 **3 个 setup errors**，报错与原回归一致。当前 `main` 的第一项已改名为 `test_the_platform_jobs_api_returns_only_mail_job_metadata`，并改为验证响应不含整个 `payload`，但三个定义仍在同一模块级循环内。
- **修复方案与复验**。将三项放回 `test_mail.py::PlatformTenantInvitationTests` 类体，把屏蔽继承用例的循环放在类定义结束后，使三项共享该类的 `setUp`、`platform_login` 和 `payload`。以当前 main 的后台任务响应契约保留第一项对 `kind=mail.send` 和无 `payload` 的断言。第三项和类内已有的 `test_invitation_and_password_are_mutually_exclusive` 覆盖相同的 HTTP 输入，可以将第三项改为直接验证请求模型的两个非法组合，保留现有的 HTTP 422 回归。先用 `pytest --collect-only -q tests/test_mail.py` 和 `unittest` loader 确认三项都在类下收集，再在允许写入的测试环境运行 `python -m pytest -q tests/test_mail.py::PlatformTenantInvitationTests` 及 `PYTHONPATH=src:tests python -m unittest -v test_mail.PlatformTenantInvitationTests`，检查三项实际执行。

## 3. 仪表盘 365 天 P95 超阈值

**定性**为一次真实的端到端尾延迟超标，环境敏感的性能门禁是优先调查方向。现有证据无法判定是数据库、应用路径、测试进程争用，还是多个因素共同导致。本次没有数据库实跑结果。

- 原回归 `unittest` 栈在 `backend/tests/test_postgres_integration.py:1036` 的 `PostgresIntegrationTests.test_dashboard_year_queries_stay_under_500ms_p95`，报 `AssertionError: 815.0478749885224 not less than 500 : /api/v1/dashboard/overview 365-day P95 was 815.0 ms`。测试写入 12 个助理 × 365 天（各 4,380 条日汇总和活跃用户事实），为每个接口串行发送 20 次 `TestClient.get`，按排序后第 19 个样本判断 P95。20 个样本下该下标符合 nearest-rank 定义，两个慢样本已经足以使 P95 超标。overview 先断言失败，因此该次 unittest 没测 report。同次 pytest 的 JUnit XML 中同一个用例通过，XML 的 18.426 s 是整个用例耗时，不能用于推算接口 P95。
- 在原 unittest 日志上按测试起止区间复算，overview 的 20 次响应全部返回 200。应用中间件 `backend/src/beework/main.py::observe_requests` 耗时中位数 **61.45 ms**，最慢三次 **589.7 / 811.2 / 9,819.3 ms**，同口径中间件 P95 为 **811.2 ms**。这和测试端到端的 **815.0 ms** 接近，慢样本已经出现在应用请求路径内。该计时包含应用处理及等待，不提供各 SQL 的执行时间，也无法区分 CPU 调度和 I/O 等待。调度日志显示两个全量测试进程同期执行，且使用各自的 PostgreSQL 库。T-085 既有同规模记录中，隔离串行曾测得 overview / report **144.6 / 61.5 ms**，五并发的两次复测中 overview 为 **1,168.4 / 426.8 ms**。这支持对运行条件敏感，不能证明这次具体由资源争用触发。
- 被测入口为 `backend/src/beework/api/dashboard.py::dashboard_overview` 和 `dashboard_report`。overview 串行计算本期和上期汇总及活跃用户、日序列、助理排名与活跃用户、日趋势和最近活动。当前趋势查询先读取全部符合筛选的助理，再把结果截取为 top 5。report 复用 `_daily` 和 `_assistant_performance`。这些都可以分段计时，目前没有证据将任一查询定为瓶颈。
- **定向运行**。在 `backend/` 取消设置 `TEST_DATABASE_URL` 后执行 `PYTHONPATH=src:tests python -m unittest -v test_postgres_integration.PostgresIntegrationTests.test_dashboard_year_queries_stay_under_500ms_p95`，结果 **跳过 1 项**（`TEST_DATABASE_URL is not set`）。该类 `setUp` 无条件执行 `TRUNCATE … RESTART IDENTITY CASCADE`、删除和插入数据。本次按约束未提供数据库地址。上述日志复算只验证历史样本分布。
- **修复方案**。在 `test_postgres_integration.py::test_dashboard_year_queries_stay_under_500ms_p95` 拆开正确性和性能断言。正确性仍验证年度请求、权限相关口径和 overview 的 5 条 365 天趋势。性能门禁放在允许写入的隔离 PostgreSQL 环境，避免与全量套件并跑，显式预热、固定种子规模、每路增加至至少 100 个计时样本，记录两条路由的 P50/P95/max 与慢样本，并保留 **500 ms** 目标及独立的冷请求记录。两个路由独立出结果，避免 overview 首次超标就丢失 report 的数据。
- 若隔离复测仍超标，在 `api/dashboard.py::dashboard_overview` / `dashboard_report` 对 `_aggregate`、`_active_users`、`_daily`、`_assistant_performance` 和 overview 的趋势、最近活动分段计时，对慢 SQL 在隔离环境采集 `EXPLAIN (ANALYZE, BUFFERS)`。若确认趋势聚合是热点，可先按现有排序选 top 5，再给趋势查询加这些助理 ID 条件，保留租户、环境、授权组织和日期口径；按实测结果决定是否优化其他 SQL。
- **复验**。定向重复 PostgreSQL 年度性能测试，记录 overview 和 report 的独立结果，另按 [T-085](T-085-dashboard-reports.md) 的五并发口径筛查。若调整路由，再跑 `backend/tests/test_dashboard_stats.py::DashboardStatsTests`，重点覆盖 365 天本期和上期、组织及环境筛选、受限角色、转移或删除组织后的历史归属。500 ms 目标见 [T-085](T-085-dashboard-reports.md) 和原 PRD NFR-002。

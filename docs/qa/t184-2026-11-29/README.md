# T-184 开发验证记录

环境为独立本地数据库 `beework_t184_acceptance`，API `18004`、Web `15184`，未修改常规开发数据库或其他 Agent 的分支。测试用户、制度、工具及项目代号均为合成数据。数据库由 T-183 验收库复制后升级；本次结果不继承 T-182 / T-183 的真实链路结论。LiteLLM / Dify / Langfuse 复用现有共享服务配置，不宣称外部服务命名空间完全隔离；网关检查按原脚本还原租户环境，本次知识库、智能体及工具资源均新建为合成验收资源。

## 已完成的真实链路

- 本次新建 Dify FAQ 知识库，等待真实索引 `synced`；员工 A 命中“提前 3 个工作日”并得到对应 FAQ 引用，浏览器已核对引用正文。员工 B 属于另一组织，检索模式为 `none`，无工具调用；浏览器查询相同制度也未取得引用。
- 员工 A 的门户内置 AI 经真实模型调用已发布业务智能体，返回项目代号“苍鹭”。`real-runs.json` 中可核对对应 `agent:` 调用及 Langfuse `oc.leaf` / `oc.tool.agent` span。
- 真实模型调用现有 API 插件执行器访问 `https://httpbin.org/anything/t184`，仅提交公开固定标记 `T184_PUBLIC_SYNTHETIC_OK`。这是实际 HTTPS 只读调用；未创建新的工具执行器。该公共服务不是 SLA 或业务写入验证。
- 同一 API 操作设为 `approval_mode=always` 后，模型提交审批，管理员通过，Worker 执行成功；第二次待审批期间关闭员工授权，再批准时执行被拒绝，错误为“资源不可用，未执行”。浏览器已分别核对成功与失败追加消息。
- `approval-results.json` 是上述两个实际审批结果；`real-runs.json` 保存内容经筛选的运行、调用、引用、UsageFact 及 Langfuse 观测名。Langfuse 使用项目现有 v2 observations 客户端；trace ID 与 run ID 的确定性派生关系已逐项核对。
- 现有 Skill 加载工具也实际调用成功。另一次 Skill 审批后因模型提供了不存在的资源参数而失败，随后使用参数明确的真实 API 操作补齐成功路径；未把该失败计为成功。
- 网关 e2e 已通过，包括临时模型 / 虚拟密钥 / 生命周期限制与还原；脚本最后输出 `Gateway end-to-end check passed.`。

## 自动化覆盖与边界

- 专项 25 项：默认空集、草稿 / 发布 / 回滚、ACL 独立撤销、权限 / CSRF / 跨租户、组织与应用可见性、席位 / 套餐 / 状态、冻结能力版本、Skill 包和正文版本、单挂载工具上限、检索前后撤权、审批期间撤权、共享调用预算。
- 专项中的受控 Provider、检索器及低层冻结快照是测试替身，不能代替上述真实服务结果。MCP 和 Dify 流程类型在本任务验证授权边界，不宣称新增真实 MCP 或流程执行验收。
- 未知非模型能力费用保留 `null`；UsageFact 的点数按测试目录价格计算，测试价格为零不代表供应商实际免费。业务智能体模型请求已有 `tool_name=agent:...` 的租户归属记录。
- 没有保存真实密钥、完整模型报文或客户正文。浏览器截图只存在本次 CUA 会话输出中，未生成本地 PNG。

浏览器已实际保存资源草稿、预览包含版本和应用标识的前后列表、发布第 5 版，并关闭测试工具员工访问。`browser-persistence.json` 记录服务端落库复核；员工 B 页面发起的新查询无检索、无工具调用。最终完整门禁 1991 项通过（717.552s）；首轮性能波动、复验结果及日志哈希见 `checks.json`。任务状态为开发完成待独立验收。

## 独占 PostgreSQL 门禁复现

共享 PostgreSQL 下的年度仪表盘 500ms 性能门槛波动，未修改的 main `e4fe229` 对照也出现 720.2ms 超限。目录中的 `gate-compose.yaml` 使用同版本 PostgreSQL 17、只监听本机 15484 端口；`native-python.sh` 只适配本机端口，不修改 / 跳过测试。该实例只用于可销毁的自动化测试，独立于保留的浏览器验收数据库。

从仓库根目录执行，将 `T184_PYTHON` 指向按 `backend/requirements.lock` 安装的 Python 环境：

```bash
export COMPOSE_FILE="$PWD/docs/qa/t184-2026-11-29/gate-compose.yaml"
export COMPOSE_PROJECT_NAME=beework-t184-gate
docker compose up -d --wait postgres
export T184_PYTHON=/path/to/python
TZ=UTC VALKEY_URL=redis://127.0.0.1:6379/0 \
  TEST_PYTHON="$PWD/docs/qa/t184-2026-11-29/native-python.sh" \
  TEST_DB_NAME=beework_t184_full ./scripts/test-postgres.sh
```

该命令仍执行原始升级 / check / 降级 / 升级 / 全量测试链路。500ms 门槛保持不变，独占实例的预检概览 307.1ms、报告 160.2ms 通过。原始各轮结果见最终 `checks.json`，不能把共享实例的失败记录抹成通过。

性能门禁的实际过程：共享实例两次完整运行分别为 561.5ms、851.6ms；main 对照为 720.2ms。独占 PostgreSQL 预检通过后，首次完整运行仍为 518.3ms，当时其他测试容器尚未结束。其他全量测试容器自然结束后，在单独窗口再次运行完整原始门禁；最终结果见 `checks.json`。没有修改仪表盘业务代码、测试断言或 500ms 门槛。

交付时仅保留三个 T-184 验收服务（API / Worker / Web）。独占门禁 PostgreSQL 容器、测试卷和网络已移除；共享实例中的 `beework_t184_full` 是可销毁自动化测试库，`beework_t184_acceptance` 是保留给独立浏览器验收的夹具库。恢复后的 API live / ready 和前端均返回 200，见 `services.json`。

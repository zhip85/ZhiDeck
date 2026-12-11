# 平台可观测：运行手册（T-123）

范围：平台自身的运行监控。Langfuse 只追踪 LLM 调用，两者通过 `trace_id` 关联（日志里的 `trace_id` 就是 Langfuse 的 trace id）。

## 1. 指标

API 在 `GET /metrics` 暴露，Worker 在 `WORKER_METRICS_PORT`（默认 9101）暴露，均为 Prometheus 文本格式。
指标由进程内自带的小模块（`backend/src/zhideck/metrics.py`）产生，没有引入 OpenTelemetry 或 prometheus_client 依赖；以后要换成 OTel，只需替换这个模块，指标名保持不变。

| 指标 | 类型 | 标签 | 说明 |
| --- | --- | --- | --- |
| `zhideck_http_requests_total` | counter | method, route, status_class | 请求数。`route` 是路由模板（如 `/api/v1/assistants/{id}`），未匹配的请求统一为 `unmatched`，原始路径永不入标签 |
| `zhideck_http_request_duration_seconds` | histogram | route | 请求延迟，可算 p50/p95/p99 |
| `zhideck_http_tenant_requests_total` | counter | tenant, status_class | 按租户的请求与错误。只有前 `METRICS_TENANT_LABEL_LIMIT`（默认 50）个租户有独立标签，其余并入 `other`；更细的租户明细看日志 |
| `zhideck_worker_jobs_total` / `zhideck_worker_job_duration_seconds` | counter / histogram | kind, outcome(succeeded/failed) | Worker 任务数与耗时 |
| `zhideck_queue_jobs` | gauge | status | 队列中各状态任务数（抓取时从库里算，仅 API 进程输出） |
| `zhideck_queue_oldest_ready_age_seconds` | gauge | — | 最老的"已到期但没开始"的任务等了多久，队列堆积的直接信号 |
| `zhideck_dependency_calls_total` / `zhideck_dependency_call_duration_seconds` | counter / histogram | dependency(litellm, dify, ragflow, langfuse), outcome | 外部依赖调用；5xx 和连接失败算 error |
| `zhideck_model_first_token_seconds` | histogram | — | 从运行开始到第一个模型 token |
| `zhideck_probe_up` | gauge | check | 最近一次合成探测结果（仅 Worker 进程输出） |
| `zhideck_process_start_time_seconds` | gauge | service | 进程启动时间 |

注意：指标是**进程内**计数，进程重启会归零，Prometheus 的 `rate()` 会正确处理。多个 API 实例各自暴露，由 Prometheus 汇总。

改名前的 `beework_*` 指标和抓取标签仍可在历史数据中查询。新的抓取结果使用 `zhideck_*` 指标和 `zhideck-*` job，图表与告警按新序列计算。Grafana 沿用现有仪表盘和数据源 UID，已有链接和面板引用可继续使用。

### 暴露与访问控制

`/metrics` 默认不需要认证，因为 Prometheus 抓取通常走内网。**生产必须二选一，推荐都做**：

1. 入口网关（Ingress / Nginx）不把 `/metrics` 转发到公网，Worker 的 9101 端口不发布到公网。
2. 设置 `METRICS_TOKEN`，抓取方带 `Authorization: Bearer <token>`（Prometheus 用 `authorization.credentials_file`）。

`METRICS_ENABLED=false` 会让两个端点都返回 404。

## 2. 日志

- 默认 JSON，每行固定字段：`ts, level, logger, message, tenant_id, run_id, trace_id, request_id`（无则为 `null`），另有 `method, route, status, duration_ms` 等调用方附加字段。`LOG_FORMAT=text` 切换成易读文本。
- 每个响应带 `X-Request-ID`；调用方传入符合 `[A-Za-z0-9._-]{8,64}` 的值会被沿用，否则生成新的。Worker 任务的 `request_id` 为 `job-<任务 id>`。
- 每个请求在结束时写一行 `request`（路由模板、状态码、耗时），健康检查与 `/metrics` 不写。
- **脱敏是第二道防线**。第一道是代码不记录消息正文与密钥。日志过滤器再做两件事：
  - 文本里匹配到的密钥形态会被替换为 `[redacted]`：`Bearer …`、`sk-…`、`bw1.…` 密文、Fernet 令牌、JWT、`token= / password= / secret= / api_key= / signature=` 之后的值（因此带 `?token=` 的下载链接也不会泄露）。
  - 通过 `extra=` 传入、名字含 `message / content / body / prompt / text / answer / query / password / secret / token / api_key / authorization / cookie / credential` 的字段，值一律改成 `[redacted]`。
  - 异常堆栈同样脱敏。
- **过滤器不能识别自由文本里的消息正文**。写日志时不要把用户消息、模型输出、知识库内容拼进 `message`；需要排查时记录 id 与长度。这条靠评审把关。

## 3. 告警与 SLO

规则在 `config/prometheus/alerts.yml` 与 `slo.yml`，阈值是起点，上线后按真实流量调整。

| 告警 | 触发 | 严重度 |
| --- | --- | --- |
| ZhiDeckApiDown / WorkerDown | 抓取失败 2 分钟 | critical |
| ZhiDeckApi5xxRatioHigh | 5xx 占比 > 2%，持续 5 分钟 | critical |
| ZhiDeckApiLatencyHigh | p95 > 2s，持续 10 分钟 | warning |
| ZhiDeckQueueBacklog | 最老可运行任务等待 > 5 分钟 | warning |
| ZhiDeckDeadJobs / JobFailureRatioHigh | 有任务重试耗尽 / 失败率 > 20% | warning |
| ZhiDeckDependencyProbeFailing | 合成探测失败 10 分钟 | critical |
| ZhiDeckDependencyErrorRateHigh | 某依赖调用错误率 > 25% | warning |
| ZhiDeckFirstTokenSlow | 首 token p95 > 5s | warning |
| ZhiDeckCertificateExpiresSoon / VerySoon | 证书 < 14 天 / < 3 天 | warning / critical |
| ZhiDeckErrorBudgetFastBurn / SlowBurn | 误差预算消耗过快（多窗口燃烧率） | critical / warning |

**证书到期告警需要 blackbox_exporter**（它提供 `probe_ssl_earliest_cert_expiry`），开发 profile 没带，部署时要加并让它探测对外域名。

**SLO**：可用性按套餐 99.5 / 99.9 / 99.95%，"好请求"= 非 5xx；30 天误差预算 = 0.5% / 0.1% / 0.05%。`slo.yml` 里的燃烧率告警写的是 99.9%，其他档位把 `0.001` 换成对应的 `1 - SLO` 即可。Prometheus 没有"每租户套餐"的概念，所以是按部署承诺的档位配一套，不是每租户一套。

告警只负责被 Prometheus 评估；**送到谁手里**（Alertmanager、短信、飞书）要在部署时接，开发 profile 没带 Alertmanager。

## 4. 合成探测

Worker 每 5 分钟执行 `probe.run`，逐个检查并写入 `health_probes` 表（区域、检查项、是否成功、耗时、失败时只存错误类名）：

- `postgres`（`SELECT 1`）、`valkey`（ping）总是检查；
- `gateway`（LiteLLM）、`tracing`（Langfuse）、`knowledge`（Dify / RAGFlow）只在已配置时检查；
- 记录保留 30 天；`health_probe.availability(db, check, since=…)` 给出时间窗内的成功率，T-103 平台总览与顶栏区域状态将读取它。

**尚未做**：登录并给测试助理发消息的完整旅程探测。它需要一个专用的探测租户和凭据，以及对真实模型的小额调用，放到有真实环境后再做。

## 5. 本地起监控

```bash
docker compose --profile observability up -d prometheus grafana
# Grafana: http://127.0.0.1:3001 （账号 admin，密码 GRAFANA_ADMIN_PASSWORD，默认 beework_local_only）
# Prometheus: http://127.0.0.1:9090
```

看板"ZhiDeck platform"自动加载（`config/grafana/dashboards/zhideck.json`）：请求量与 5xx、延迟分位、最慢路由、队列、Worker 任务、依赖延迟与错误率、首 token、探测、30 天可用率、分租户请求。

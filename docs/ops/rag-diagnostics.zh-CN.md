# BeeWork RAG 效果诊断与知识引擎接入方案

2026-12-14 · 代码基线 `b191adc` · 本机常驻 BeeWork / Dify Cloud · 调研报告

## 决策摘要

**P0 恢复有内容库的检索并核对配额，P1 在 Dify 上建立中文基线并调参，P2 用同一语料比较百炼。** 当前 Dify 可读取知识库、文档和分片，但以实际运行参数检索文档时返回 HTTP 400，错误体报告底层 `Collection not found`。FAQ 以同样的语义配置检索也返回 HTTP 400，底层报告向量维度不匹配。连续探测还触发了套餐限流 HTTP 403。索引可用性和限流是首要问题，本轮缺少成功召回数据，无法量化当前中文质量或百炼的相对增益。

百炼适合作为**按知识库启用的可选托管引擎**。有中国内地驻留要求且允许委托云服务处理的数据，可考察华北 2（北京）。要求原文、查询和向量处理全程留在客户控制环境的数据，需要自托管引擎及同一边界内的模型、向量库、日志和备份。现有 Dify 工作流与原生知识检索是两条集成路径，本方案只涉及后者。正式接入需更新当前 Dify 默认的架构决策并单独立项。 [任务看板](../tasks/README.md) · [架构约定](../architecture.md) · [百炼 API 指南](https://help.aliyun.com/zh/model-studio/rag-knowledge-base-api-guide)

## 当前 Dify 链路

本机 PostgreSQL（迁移头 `0106_app_management`）有两个未删除且已同步的 Dify 知识库，文档阈值分别为 0.40、0.62，FAQ 阈值均继承文档阈值，领先差均为 0.05。两个库都是语义模式。有内容的 0.40 库包含 1 份已索引文档和 2 条已发布 FAQ，0.62 库在 Dify 中为空。以下结果适用于本机所连接的工作空间，生产租户配置需要单独核查。

| 项目 | BeeWork 代码和运行配置 | 真实 Dify 元数据 |
| --- | --- | --- |
| 文档分块 | 默认 `semantic` 映射到 Dify `automatic`。`fixed_512` 使用换行和 `max_tokens=512`；`by_heading` 使用换行加井号和 `max_tokens=1000`。两种自定义模式清理多余空白，保留 URL 和邮箱，代码未显式传 overlap。上传固定发 `Chinese Simplified`，两个库业务语言均为 `multilingual`。 | 唯一已索引文档为 `text_model` / 简体中文，自动规则返回换行分隔、`max_tokens=500`、`chunk_overlap=50`。共 144 个分片，第一页的 10 个分片实际报告为 194–615 tokens，预算估算应使用实际长度分布。 |
| FAQ 分块 | 文档与 FAQ 使用独立 dataset。每条 FAQ 将问题、别名、答案拼成 `text_model` 文档，按四个连续换行切分，`max_tokens=1000`，设计目标是一条一片。 | 有内容库的 FAQ dataset 有 2 份文档。 |
| Embedding | 两库业务字段均为 `bge-m3`。适配器对该值省略模型和供应商字段，让工作空间选择实际模型。另两项映射到 OpenAI `text-embedding-3-large`、Cohere `embed-multilingual-v3.0`。 | 有内容的文档库和 FAQ 库均为通义 `text-embedding-v2`（`langgenius/tongyi/tongyi`）；空库的两个 dataset 都为 OpenAI `text-embedding-3-large`（`langgenius/openai/openai`）。四个 dataset 均为 `high_quality`。 |
| 召回量 | 智能体 DSL 默认 5，范围 1–20；本机 11 份未删除已发布智能体的版本记录均为 5。标准 FAQ 直答探测取 3；后台召回测试默认 5，范围 1–20。常规链路逐库串行请求，每个 dataset 同样取 K，合并后按分数截为全局 K。 | dataset 默认配置的 `top_k=2`；BeeWork 调 `/datasets/{id}/retrieve` 时明确传入自己的 K。 |
| 模式、阈值与重排 | 支持语义、全文、加权混合；混合向量权重默认 0.70。语义和混合请求附带阈值，收到结果后再过滤；全文跳过相似度阈值。所有请求显式 `reranking_enable=false`。FAQ 直答只比较过阈值的结果，若有两个及以上才判断领先差；L3 有过阈值的 FAQ 上下文时跳过文档检索。 | 有内容的两个 dataset 默认是混合检索、重排已开、阈值未启用。运行时发的是自己的语义配置和显式关闭重排。所有 dataset 的 Dify 权限字段均为 `all_team_members`。 |

代码入口为 [Dify 适配器](../../backend/src/zhideck/integrations/dify.py)、[运行时召回](../../backend/src/zhideck/runtime/retrieval.py)、[智能体 DSL](../../backend/src/zhideck/runtime/dsl.py)、[FAQ 直答](../../backend/src/zhideck/intent_service.py)和[召回测试](../../backend/src/zhideck/api/knowledge.py)。运行时从当前租户的有效知识库记录解析远端 ID，过滤失效/空 dataset，再走 FAQ、文档、上下文与引用链路。工作空间成员通过 Dify 本身可见的范围要单独核对。 [挂载解析](../../backend/src/zhideck/knowledge_mounts.py) · [运行时执行](../../backend/src/zhideck/runtime/compiler.py)

## 中文效果与故障证据

| 检查 | 结果 |
| --- | --- |
| 元数据 | Dify Cloud 4 个 dataset 详情、1 个文档详情和分片第一页均返回 HTTP 200。PostgreSQL 和 Dify 文档状态均显示索引已完成。 |
| 第一轮中文召回 | 对有内容库发送 9 个检索请求，覆盖「等待期」、长问法、FAQ 改述和无关问题，文档用语义／全文／混合，FAQ 用语义，阈值设为 0 观察原始召回。9 次均 HTTP 400，第一轮只保留状态码。FAQ 冒烟用 K=2，随后按运行时 K=3 复测。 |
| 运行参数复测 | 文档语义 K=5、阈值 0.40、关闭重排返回 HTTP 400 `invalid_param`，错误信息内嵌底层 HTTP 404 `Collection not found`。同库的零阈值、FAQ K=3 和省略检索配置的请求随后均返回 HTTP 403，明确提示套餐知识库请求限流。短间隔的两次复测仍为 403。冷却后，用租户知识库解析和实际 `EngineRetriever` 请求，确认文档/FAQ 均进入挂载引用，FAQ 优先路径返回 HTTP 400。按相同运行时配置分别单查（语义 K=5、阈值 0.40、关闭重排），FAQ 返回 HTTP 400，错误体报告向量维度不匹配，文档再次返回 HTTP 400 与底层 `Collection not found`。 |
| 历史中文基线 | T-180 的真实 Dify 小样本「理赔需要什么材料」，K=3，语义分 0.363，混合向量权重 0.8 / 0.2 时为 0.29 / 0.073，全文为空。T-177 的观察中原句 FAQ 约 0.65–0.68，改述可能低于 0.62。这些结果只说明该语料上长句全文可能漏召回，以及模式和分数阈值需要分别校准。 |

`Collection not found` 指向 Dify 检索对应的 collection 无法访问。FAQ 响应表明查询向量与 FAQ 索引期望的维度不一致；需从 Dify 配置和支持侧核对索引构建模型、查询模型与实际输出维度。文档 collection 的索引缺失、路由或工作空间异常也需要在供应商侧定位。逐库调用抛错时，常规 FAQ 优先召回会在搜索文档前中断。成功读取分片和 `synced` 状态不足以证明可召回。当前样本无法计算 Recall、MRR、答案正确率或对比重排收益。此次仅从现有栈读取 PostgreSQL 与 Dify 元数据，并发送中文检索探测，未调用生成模型、未上传或修改库内容；未连百炼或 RAGFlow。 [T-180 真实探测](../tasks/T-180-kb-retrieval-settings.md) · [历史 FAQ 观察](../development-status.md)

## 百炼接入成本、数据合规与开源兼容

| 维度 | Dify 现状及自托管路径 | 百炼托管 RAG |
| --- | --- | --- |
| 工程接入 | 已覆盖库创建、文档/FAQ、异步索引、片段预览、检索与引用。自托管另计部署、升级、备份、向量库和模型运维。Cloud 工作空间配额、订阅和提供方用量按现有账单核算。 | 首选按索引 `Retrieve` 返回原始切片。工作空间、上传/导入、异步状态、文档与切片 ID、引用、删除、限流和对账需适配。DashScope Knowledge REST 用工作空间 API Key，阿里云 OpenAPI 另有 AccessKey 鉴权。已发布的跨库 `Search` 服务使用独立服务 ID，留到需要、且能约束授权范围时评估。 |
| 数据路径 | Dify Trust Center 标示服务器位于 AWS 美国区域；当前只证实连至 Dify Cloud 和具体 embedding 供应商，工作空间的合同地域与子处理方尚待查。自托管可控制部署地，外部模型、插件、追踪和备份仍要逐项核对。 | 官方文档注明中国站知识库支持华北 2（北京），国际站支持新加坡。官方隐私说明称客户数据不用于模型训练，也说明会存储模型和应用调用数据。合同需覆盖原文件、切片、向量、查询、日志/备份、访问与子处理方、留存和删除验证。 |
| 开源与可迁移性 | Dify 自托管源码采用 Apache 2.0 加附加条件，多工作空间商业部署须核查授权。RAGFlow 上游采用 Apache 2.0，BeeWork 已有可选适配器，真实实例尚未验收。 | REST/SDK 协议可被开源项目消费，托管的索引、检索策略和运维仍绑定百炼。可从 BeeWork 原件和已发布 FAQ 重建各引擎索引；切片 ID、向量与分数不作跨引擎复用。BeeWork 的现有发行条款独立适用。 |

来源：[Dify Cloud 价格](https://dify.ai/pricing/dify-cloud) · [Dify 部署地域](https://security.dify.ai/faq) · [Dify 许可证](https://github.com/langgenius/dify/blob/main/LICENSE) · [RAGFlow 许可证](https://github.com/infiniflow/ragflow/blob/main/LICENSE) · [百炼合规与隐私](https://help.aliyun.com/zh/model-studio/privacy-notice) · [百炼 Knowledge API 概览](https://help.aliyun.com/zh/model-studio/rag-api-overview) · [BeeWork 许可证](../../LICENSE)

**接入工作量估算（单工程师，有可用北京工作空间和脱敏语料）**。只读 PoC 2–3 个工作日，验证文件解析、独立检索、切片定位、重排开关和账单。生产适配预计再投入 8–13 个工作日，包含生命周期、错误分类、租户凭据、引用、灰度/回滚、删除验证和合约测试。客户合规审批、供应商支持响应、全量迁移与上线排期另计。

**账单示例（北京，30 天，未抵扣）**。按百炼公开价，文档和 FAQ 分开建 2 个标准库，规格费约 43.20 元/月，标准版规格标称 1 QPS。旗舰版 1 RCU 连续运行约 144 元/月，按实际所需规格实例数计。两款示例模型 `text-embedding-v4`、`qwen3-rerank` 均按 0.5 元/百万输入 tokens 计算。若初次索引 500 万 tokens，向量化约 2.50 元；每月 1 万次检索，每次只查一个库，查询 50 tokens、去重后 20 个候选且平均 300 tokens，查询向量约 0.25 元、重排约 30 元，持续月费约 73.45 元。相同参数、每次都分别查两个库约 103.70 元/月。若每次一库的候选增至 100，单库路径的重排项约 150 元/月。模型生成费、独立存储、可选元数据/改写模型和税费另核。费用需要按实际候选数、查询扇出、切片长度和账单回填，候选 K 与最终注入 K 应分别配置。 [知识库计费](https://help.aliyun.com/zh/model-studio/billing-for-knowledge-base) · [创建与召回参数](https://help.aliyun.com/zh/model-studio/rag-api-create-index)

**数据准入**。先用合成或获准脱敏语料试点。真实数据上线前确认客户要求和合同数据流，分别核实文档导入、嵌入、重排、LiteLLM 生成、Langfuse 追踪、备份的位置和保留策略。每租户绑定授权工作空间和凭据，审查 RAM 权限和密钥轮换，上传/调用/删除可审计。对象删除需验证索引、副本和独立数据源是否都已处理，并按合同确认备份到期清理。 [百炼文档与删除](https://help.aliyun.com/zh/model-studio/rag/documents) · [百炼管理 API 指南](https://help.aliyun.com/zh/model-studio/rag-knowledge-base-api-guide)

## 可插拔后端

1. **复用知识引擎协议。** 在 `integrations/knowledge_engine.py` 扩展显式引擎注册和能力声明，新增 `BailianClient`，将引擎类型、地域、工作空间和密钥引用绑定到租户批准的配置。未知引擎显式失败。按库启用，存量 Dify/RAGFlow 配置继续解析。检索层只收租户授权后解析的知识库 ID 和版本，权限同时约束索引选择和切片回包。知识引擎负责索引内的解析、向量和重排，BeeWork 的生成模型仍经 LiteLLM，追踪仍经 Langfuse。
2. **补齐生命周期与能力校验。** 映射库创建/查询、文件上传租约与导入、索引任务轮询、切片预览、独立检索、删除。保留内部 `kb_id` / 文档 ID / FAQ ID，独立保存 workspace、index、file/doc、job 和片段映射。百炼 FAQ 需验证单段写入或单文档切片规则，以及发布、更新、下线、过期和清理的读写一致性。使用按租户和代次的幂等同步、失败可重试和孤儿清扫。无法等价映射的分块、检索和重排组合由引擎能力校验返回明确错误。
3. **将候选、精排和最终 K 分开。** PoC 为百炼显式设置向量/全文候选与重排状态，在检索结果上映射原文与引用位置。每个引擎、检索模式、重排模型分别校准阈值和 FAQ 领先差；同一次多库检索先保证库内排序，再用经过 A/B 验证的 rank fusion（例如 RRF）合并文档候选并去重。FAQ 直答继续用本库验过的阈值和领先差，无已校准跨引擎规则时避免自动直答冲突。运行时保留租户边界、最终 context K、引用和超时预算。
4. **并行建立影子索引，完成后再切读。** 用本地原件及 FAQ 建立新索引，原件可用性和 URL 内容版本先对账。以知识库为单位记录活动/候选代次及源版本，切换前核对所有任务终态、权限、引用和中文烟测，并追平并发内容变更；通过版本校验原子切读。保留合规允许期限内的旧索引和对应引用映射以便回滚，切换完成再按策略清理。现有重建 hook 立即排队并切换库指针、随后删除旧库，跨引擎切换需要新增就绪门禁。影子查询仅发往已获准目的地，降级和回滚受同样的数据政策约束。
5. **验收后再开放生产入口。** 合约测试覆盖成功、参数非法、403、跨租户 404、幂等与并发、索引异步失败、引用一致性和迁移/回滚。真实百炼用北京隔离工作空间跑上传、解析、检索、引用和双层删除，并对照未授权索引、重排开关、实际用量及 429/限流语义。日志记录引擎、阶段、耗时、状态和候选计数，避免采集原文、查询、密钥和签名 URL。将真实空召回、索引不可用、限流和权限错误分别计数；只对确认瞬时的错误按预算退避。

实现位置参考 [KnowledgeEngine 协议](../../backend/src/zhideck/integrations/knowledge_engine.py)、[索引重建](../../backend/src/zhideck/knowledge.py)、[文档重建 hook](../../backend/src/zhideck/documents.py)、[FAQ 同步 hook](../../backend/src/zhideck/faqs.py)和[百炼检索模式](https://help.aliyun.com/zh/model-studio/rag-knowledge-retrieval)。

## 提效优先级与对照评测

| 顺序 | 动作 | 如何判断有效 |
| --- | --- | --- |
| P0 · 可用性 | 从 Dify 后台或支持侧核对索引与套餐；以具体 dataset 和受控追踪 ID 排查文档 collection，核对 FAQ 索引维度与查询模型实际维度。必要时先在允许的数据范围建同配置影子库，点检覆盖文档与 FAQ，再切换并保留回滚。增加对索引缺失、限流和成功空召回的独立观测，同时标明实际 embedding 和重排参数。 | 一个成功 API 请求可返回已知文档片段和 FAQ 引用；无答案对照正常返回空。按当前流量测错误率、限流和延迟，确认并发峰值在工作空间配额内。 |
| P1 · 基线与调参 | 在同一份固定索引和语料上从语义/K=5起步。比较 K=3/5/10，分扫描语义与混合权重 0.7/0.85，全文单独评估短术语、编号和专名；用评分分布校准 FAQ 阈值与领先差，补高频改述。重点检查长文档标题、列表、表格和切片跨段，再按失败样本比较自动、标题感知与短块。 | 在 60–100 条脱敏中文问题上标注答案片段与来源，覆盖长问法、近义、短术语/编号、相似 FAQ、跨文档和无答案。固定文档版本及 LiteLLM 生成模型，记录 Recall@5、MRR@5、FAQ 误直答、引用正确率、拒答准确率、p50/p95 与请求错误率。按问题类别报告样本量和变化。 |
| P2 · 重排及百炼对照 | 先在有能力的现有引擎上测开启重排的独立效果，再对照 Dify 最佳配置与百炼北京 PoC；百炼先测试 20 个左右的去重候选、最终 5 条，并记录重排开关前后账单和延迟。只有在质量、地域、成本或可用性有明确收益时才推进生产适配。 | PoC 可暂定 Recall@5 提升 ≥5 个百分点，或在召回等效时满足明确的地域/可用性目标。FAQ 误直答与引用准确率不得退化；p95、每千问成本、稳定性和删除验证均满足试点租户约定。先确定目标再开放生产流量。 |
| P3 · 进一步优化 | 只在评测归因指向 embedding、多库扇出或复杂版式后投入：比较可核验的 `bge-m3` 或其他候选、约束请求并发与总预算、按授权范围缩小检索集、验证结构化切片。 | 每次只改一个变量，跟踪受益问题类别和成本。重新索引时复用 P0 的影子库验收、切换和回滚流程。 |

验证范围为资料核对、代码走查、常驻栈状态、只读 SQL、真实 Dify 元数据与检索冒烟。本次交付为诊断文档，应用代码、接口和迁移均未改动。

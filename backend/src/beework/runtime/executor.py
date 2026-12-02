"""Execute a queued run: compile its frozen DSL, stream the graph, publish events, record the result."""

import logging
import time
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import openai
from langchain_core.language_models import BaseChatModel
from langgraph.types import Command
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

import beework.agent_teams  # noqa: F401  (registers the leaf-agent tool provider and the agent mount resolver)
import beework.capability_registry  # noqa: F401  (keeps the unified capability entries derived from their sources)
import beework.capability_service  # noqa: F401  (registers the MCP tool provider and the mcp mount resolver)
import beework.skill_service  # noqa: F401  (registers the skill load tool and the skill mount resolver)
from beework import logging_setup, metrics, model_catalog
from beework.compliance import get_policy
from beework.conversations import append_message, history_for_run
from beework.events import emit_event
from beework.faqs import record_hits as record_faq_hits
from beework.gateway_sync import tenant_gateway_key
from beework.governance.glossary_runtime import dictionary as glossary_dictionary
from beework.governance.pii_engine import scan
from beework.governance.runtime_policy import build_policy
from beework.integrations.knowledge_engine import KnowledgeEngineError
from beework.integrations.litellm import GatewayError, model_alias
from beework.intent_service import (
    build_candidates,
    candidate_of,
    config_from_dsl,
    faq_answer,
    load_pending,
    load_scope,
)
from beework.knowledge_mounts import resolve_knowledge_bases
from beework.memory import load_memory_context
from beework.models import Tenant, TenantModelEnvironment
from beework.models.assistants import Assistant
from beework.models.channels import ChannelInstance
from beework.models.conversations import Conversation
from beework.models.jobs import RunEvent
from beework.models.runtime import Run
from beework.models.tools import ToolInvocation
from beework.pii import make_redactor, redact_data, redact_for_tenant
from beework.runtime import components_stage  # noqa: F401  (registers the components stage)
from beework.runtime import (
    glossary_stage as _glossary_stage,  # noqa: F401  (registers the glossary_rewrite stage)
)
from beework.runtime import (
    memory_stage as _memory_stage,  # noqa: F401  (registers the memory stage)
)
from beework.runtime import (
    pii_stage as _pii_stage,  # noqa: F401  (registers the pii_input / pii_output stages)
)
from beework.runtime.checkpointer import delete_run_checkpoint, postgres_checkpointer
from beework.runtime.compiler import RuntimeDeps, StageClock, _system_prompt, compile_assistant
from beework.runtime.components_stage import ComponentRuntime, active
from beework.runtime.dsl import AssistantDSLv1, KnowledgeBaseRef
from beework.runtime.errors import RunCancelled, RunTimedOut, RuntimeFailure
from beework.runtime.intent import (
    Candidate,
    ClassifyResult,
    LlmJsonClassifier,
    Slots,
    extract_arguments,
    trivial_arguments,
)
from beework.runtime.llm import build_chat_model, build_intent_model, build_rewrite_model
from beework.runtime.oc import INTENT_ATTEMPT_SECONDS
from beework.runtime.pii_stage import holds_output
from beework.runtime.retrieval import EngineRetriever, Retriever
from beework.runtime.rewrite import RewriteResult, active_steps, rewrite
from beework.runtime.route_stage import FaqAnswer, IntentRuntime
from beework.runtime.tool_runtime import ToolRuntime
from beework.runtime.tracing import TraceHandle, trace_run
from beework.tools.executor import ToolContext, invoke_tool
from beework.worker.events import publish_run_event

logger = logging.getLogger(__name__)

LLMFactory = Callable[[Run, AssistantDSLv1], BaseChatModel]
SERVING_TENANT_STATUSES = frozenset({"trial", "active", "grace"})
CANCEL_POLL_SECONDS = 0.5
TOKEN_FLUSH_SECONDS = 0.1
TOKEN_FLUSH_CHARS = 120


def run_metadata(run: Run) -> dict[str, str]:
    metadata = {
        "tenant_id": str(run.tenant_id),
        "assistant_id": str(run.assistant_id),
        "run_id": str(run.id),
        "source": run.source,
        "environment": run.environment,
        "version": str(run.version_id) if run.version_id else f"draft:{run.draft_row_version}",
    }
    if run.conversation_id:
        metadata["conversation_id"] = str(run.conversation_id)
    return metadata


def gateway_llm(db: Session, run: Run, dsl: AssistantDSLv1) -> BaseChatModel:
    return gateway_llm_for(db, run.tenant_id, run.environment, dsl, run_metadata(run))


def gateway_llm_for(
    db: Session, tenant_id: UUID, environment_name: str, dsl: AssistantDSLv1, metadata: dict[str, str]
) -> BaseChatModel:
    environment = db.scalar(
        select(TenantModelEnvironment).where(
            TenantModelEnvironment.tenant_id == tenant_id,
            TenantModelEnvironment.environment == environment_name,
        )
    )
    if environment is None:
        raise RuntimeFailure("runtime.gateway_not_ready", "该环境尚未配置模型")
    try:
        api_key = tenant_gateway_key(environment)
    except GatewayError as exc:
        raise RuntimeFailure("runtime.gateway_not_ready", str(exc)) from exc
    except ValueError as exc:
        raise RuntimeFailure("runtime.gateway_not_ready", "环境网关密钥不可用，请重新保存模型配置") from exc
    effective = dsl
    # T-014: the frozen snapshot may name a model that was disabled since it was published. Resolve it
    # against the current catalog, and give the gateway one degradation target for a failed call.
    resolved = model_catalog.resolve_runtime_model(db, effective.model_alias)
    effective = effective.model_copy(update={"model_alias": resolved.alias})
    info = dict(metadata)
    if resolved.switched_from:
        info["model_fallback_from"] = resolved.switched_from
    return build_chat_model(effective, api_key=api_key, metadata=info, fallbacks=resolved.fallbacks)


def gateway_rewrite_llm(db: Session, run: Run, dsl: AssistantDSLv1) -> BaseChatModel:
    return gateway_rewrite_llm_for(db, run.tenant_id, run.environment, dsl, run_metadata(run))


def gateway_rewrite_llm_for(
    db: Session, tenant_id: UUID, environment_name: str, dsl: AssistantDSLv1, metadata: dict[str, str]
) -> BaseChatModel:
    """Resolve the configured rewrite model through the same gateway for runs and route evaluations."""
    environment = db.scalar(
        select(TenantModelEnvironment).where(
            TenantModelEnvironment.tenant_id == tenant_id, TenantModelEnvironment.environment == environment_name
        )
    )
    if environment is None:
        raise RuntimeFailure("runtime.gateway_not_ready", "该环境尚未配置模型")
    resolved = model_catalog.resolve_runtime_model(
        db,
        model_alias(UUID(dsl.oc.rewrite.model_id)) if dsl.oc.rewrite.model_id else dsl.model_alias,
    )
    info = {**metadata, "purpose": "rewrite"}
    if resolved.switched_from:
        info["model_fallback_from"] = resolved.switched_from
    return build_rewrite_model(
        resolved.alias, api_key=tenant_gateway_key(environment), metadata=info, fallbacks=resolved.fallbacks
    )


def gateway_intent_llm(db: Session, run: Run, dsl: AssistantDSLv1) -> BaseChatModel:
    return gateway_intent_llm_for(db, run.tenant_id, run.environment, dsl, run_metadata(run))


def gateway_intent_llm_for(
    db: Session, tenant_id: UUID, environment_name: str, dsl: AssistantDSLv1, metadata: dict[str, str]
) -> BaseChatModel:
    """Build the catalog-backed L2 model for a runtime or evaluation."""
    environment = db.scalar(
        select(TenantModelEnvironment).where(
            TenantModelEnvironment.tenant_id == tenant_id, TenantModelEnvironment.environment == environment_name
        )
    )
    if environment is None:
        raise RuntimeFailure("runtime.gateway_not_ready", "该环境尚未配置模型")
    resolved = model_catalog.resolve_runtime_model(
        db,
        model_alias(UUID(dsl.oc.intent.model_id)) if dsl.oc.intent.model_id else dsl.model_alias,
    )
    info = {**metadata, "purpose": "intent"}
    if resolved.switched_from:
        info["model_fallback_from"] = resolved.switched_from
    return build_intent_model(
        resolved.alias, api_key=tenant_gateway_key(environment), metadata=info, fallbacks=resolved.fallbacks,
        timeout=min(INTENT_ATTEMPT_SECONDS, dsl.oc.intent.timeout_seconds),
    )


def _intent_model(bind: Any, run: Run, dsl: AssistantDSLv1) -> BaseChatModel:
    """Build the classifier model from a session of its own (the graph thread must not use the run's session)."""
    with Session(bind=bind) as side:
        return gateway_intent_llm(side, run, dsl)


def _component_runtime(bind, run: Run) -> ComponentRuntime | None:
    """The components of the channel this conversation came through, as its *published snapshot* froze them (OC-074, CHN-025)."""
    if run.conversation_id is None:
        return None
    with Session(bind=bind) as side:
        channel_id = side.scalar(select(Conversation.channel_instance_id).where(Conversation.id == run.conversation_id))
        channel = side.scalar(select(ChannelInstance).where(ChannelInstance.id == channel_id, ChannelInstance.tenant_id == run.tenant_id)) if channel_id else None
        snapshot = channel.published_snapshot if channel is not None and channel.status in ("active", "error") else None
        if not snapshot or not snapshot.get("components"):
            return None
        return ComponentRuntime(components=list(snapshot["components"]), channel_name=str(snapshot.get("name") or channel.name))


def _intent_runtime(
    bind: Any, run: Run, dsl: AssistantDSLv1, *, trace: Any, check_stop: Callable[[], None], guard: Callable[[str], str],
    end_user: str | None, llm_factory: LLMFactory | None, retriever: Retriever, deadline: float | None = None,
) -> IntentRuntime | None:
    """What the route stage works with (T-161): the agent's scope read from the capability registry, the classifier and the argument
    extractor, the calls of path A and FAQ answers. Every database access uses a session of its own: the stage runs in a graph worker
    thread. ``None`` when nothing is in scope — then the agent simply answers."""
    config = config_from_dsl(dsl)
    with Session(bind=bind) as side:
        scope = load_scope(side, run.tenant_id, config)
        from beework.portal_resource_runtime import filter_entries
        scope.entries = {str(e.id): e for e in filter_entries(side, run.tenant_id, run.id, list(scope.entries.values()))}
    if not scope.entries:
        return None
    model: list[BaseChatModel] = []

    def llm() -> BaseChatModel:
        if not model:  # built on first use, so a missing key only costs the judgement
            model.append(llm_factory(run, dsl) if llm_factory else _intent_model(bind, run, dsl))
        return model[0]

    def candidates(query: str) -> list[Candidate]:
        with Session(bind=bind) as side:
            from beework.portal_resource_runtime import filter_entries
            current = load_scope(side, run.tenant_id, config)
            current.entries = {str(e.id): e for e in filter_entries(side, run.tenant_id, run.id, list(current.entries.values()))}
            return build_candidates(side, run.tenant_id, config, current, query, dsl.oc.intent.recall_k)

    def classify(query: str, history: list[dict[str, str]], found: list[Candidate]) -> ClassifyResult:
        try:
            classifier = LlmJsonClassifier(llm(), dsl.oc.intent, callbacks=trace.callbacks)
        except Exception:
            logger.warning("Intent classifier model unavailable", exc_info=True)
            return ClassifyResult(failure="error")
        return classifier.classify(query, history, found)

    def extract(target: Candidate, query: str, history: list[dict[str, str]]) -> Slots:
        if trivial_arguments(target.kind, target.input_schema, query) is not None:
            return extract_arguments(None, target, query, history)  # type: ignore[arg-type]  # needs no model
        try:
            return extract_arguments(llm(), target, query, history, callbacks=trace.callbacks)
        except Exception:
            logger.warning("Argument extraction unavailable", exc_info=True)
            return Slots("failed", problems=["error"])

    def invoke(target: Candidate, args: dict[str, Any], stream: Callable[[str], None] | None = None):
        with Session(bind=bind) as side:
            ctx = ToolContext(
                tenant_id=run.tenant_id, allowed=frozenset({target.tool}), run_id=run.id, conversation_id=run.conversation_id, assistant_id=run.assistant_id, end_user=end_user,
                guard_output=guard, span=trace.span, environment=run.environment, check_stop=check_stop, stream=stream, deadline=deadline,
            )
            result = invoke_tool(side, ctx, target.tool, args)
            side.commit()  # a Chatflow call binds its Dify conversation
            return result

    def faq(target: Candidate, query: str) -> FaqAnswer | None:
        return faq_answer(bind, run.tenant_id, target, query, retriever)

    def pending() -> Candidate | None:
        with Session(bind=bind) as side:
            current = side.get(Run, run.id)
            entry_id = load_pending(side, current) if current is not None else None
        entry = scope.entries.get(entry_id or "")
        return candidate_of(entry) if entry is not None else None

    return IntentRuntime(callable_by_id=scope.callable_by_id(), candidates=candidates, classify=classify, extract=extract, invoke=invoke, faq=faq, pending=pending,
                         faq_bases=[candidate_of(e) for e in scope.entries.values() if e.kind == "kb"])  # FAQ-first is not a per-base switch any more


def _rewrite_model(bind: Any, run: Run, dsl: AssistantDSLv1) -> BaseChatModel:
    """Build the rewrite model from a session of its own (the graph thread must not use the run's session)."""
    with Session(bind=bind) as side:
        return gateway_rewrite_llm(side, run, dsl)


def classify_error(exc: Exception) -> RuntimeFailure:
    """Turn a provider/gateway error into a short Chinese message; never echo the raw error body.

    The failing OC stage (set by the pipeline wrapper) is carried on the returned failure.
    """
    failure = _classify(exc)
    failure.stage = failure.stage or getattr(exc, "beework_stage", None)
    return failure


def _classify(exc: Exception) -> RuntimeFailure:
    if isinstance(exc, RuntimeFailure):
        return exc
    if isinstance(exc, KnowledgeEngineError):
        # The user sees a fixed message; operators get the engine's (already sanitized) reason in the Worker log.
        logger.warning("Knowledge retrieval failed: %s", exc)
        return RuntimeFailure("runtime.knowledge_error", "知识库检索失败，请检查知识引擎状态后重试")
    if isinstance(exc, openai.APITimeoutError):
        return RuntimeFailure("runtime.model_timeout", "模型响应超时")
    if isinstance(exc, openai.APIConnectionError):
        return RuntimeFailure("runtime.gateway_unreachable", "无法连接 AI 网关")
    if isinstance(exc, openai.APIStatusError):
        if exc.status_code in {401, 403}:
            return RuntimeFailure("runtime.gateway_denied", "AI 网关拒绝了请求，请检查环境密钥与模型授权")
        if exc.status_code == 429:
            return RuntimeFailure("runtime.rate_limited", "模型请求过于频繁，请稍后重试")
        return RuntimeFailure("runtime.model_error", f"模型调用失败（{exc.status_code}）")
    logger.exception("Unexpected runtime error")
    return RuntimeFailure("runtime.internal", "运行时内部错误")


class _TokenBuffer:
    """Coalesce streamed tokens into fewer persisted events."""

    def __init__(self, db: Session, run: Run) -> None:
        self.db, self.run = db, run
        self.parts: list[str] = []
        self.size = 0
        self.last_flush = time.monotonic()
        self.started = self.last_flush
        self.first_token_seen = False

    def add(self, text: str) -> None:
        if not self.first_token_seen:
            self.first_token_seen = True
            elapsed = time.monotonic() - self.started
            self.run.first_token_ms = int(elapsed * 1000)
            metrics.FIRST_TOKEN.observe(elapsed)
        self.parts.append(text)
        self.size += len(text)
        if self.size >= TOKEN_FLUSH_CHARS or time.monotonic() - self.last_flush >= TOKEN_FLUSH_SECONDS:
            self.flush()

    def flush(self) -> None:
        if self.parts:
            publish_run_event(
                self.db, self.run.id, "token", {"text": "".join(self.parts)}, tenant_id=self.run.tenant_id
            )
            self.parts, self.size = [], 0
        self.last_flush = time.monotonic()


def _pause_for_confirmation(db: Session, run: Run, confirmation: dict[str, Any], *, previous: dict[str, Any]) -> None:
    """Persist only safe display data; the continuation remains in the LangGraph checkpoint."""
    redactor = lambda text: redact_for_tenant(db, run.tenant_id, text)  # noqa: E731
    payload = redact_data(confirmation["display"], redactor)
    confirmation_seq = int(previous.get("seq") or 0)
    run.status = "awaiting"
    run.pending_confirmation = {
        "status": "pending",
        "seq": confirmation_seq,
        "display_payload": payload,
        "call_index": confirmation["continuation"].get("call_index"),
    }
    publish_run_event(
        db, run.id, "confirmation_required",
        {
            "run_id": str(run.id),
            "conversation_id": str(run.conversation_id) if run.conversation_id else None,
            "tool": payload.get("tool"), "description": payload.get("description"),
            "steps": payload.get("steps") or [], "write_steps": payload.get("write_steps") or [],
            "arguments": payload.get("arguments") or {},
            "confirmation_seq": confirmation_seq,
            "call_index": confirmation["continuation"].get("call_index"),
        },
        tenant_id=run.tenant_id,
    )


def _finish(
    db: Session,
    run: Run,
    status: str,
    event_type: str,
    data: dict[str, Any],
    *,
    started: float | None,
    error: RuntimeFailure | None = None,
    output: dict[str, Any] | None = None,
    trace_url: str | None = None,
    timings: StageClock | None = None,
) -> None:
    run.status = status
    run.finished_at = datetime.now(UTC)
    run.pending_confirmation = None
    run.latency_ms = int((time.monotonic() - started) * 1000) if started is not None else None
    run.output = output
    run.trace_url = trace_url
    if error is not None:
        run.error_code, run.error, run.error_stage = error.code, error.message[:500], error.stage
    if timings is not None:
        run.stage_ms, run.pipeline_ms = dict(timings.stage_ms), timings.pipeline_ms
    db.commit()
    publish_run_event(db, run.id, event_type, data, tenant_id=run.tenant_id)
    scrub_run_content(db, run)


def scrub_run_content(db: Session, run: Run) -> None:
    """Under a redacting policy, do not keep raw conversation text in run rows and events (SET-070).

    Streaming clients already received the raw tokens; afterwards the per-token events are dropped and
    the ``done`` event keeps only the redacted answer, so a later replay shows the redacted text.
    """
    if not get_policy(db, run.tenant_id).redact_pii:
        return
    if run.input and isinstance(run.input.get("message"), str):
        run.input = {**run.input, "message": redact_for_tenant(db, run.tenant_id, run.input["message"])}
    if run.output and isinstance(run.output.get("text"), str):
        run.output = {**run.output, "text": redact_for_tenant(db, run.tenant_id, run.output["text"])}
    db.execute(delete(RunEvent).where(RunEvent.run_id == run.id, RunEvent.type == "token"))
    for event in db.scalars(select(RunEvent).where(RunEvent.run_id == run.id, RunEvent.type == "done")):
        if isinstance(event.data.get("text"), str):
            event.data = {**event.data, "text": redact_for_tenant(db, run.tenant_id, event.data["text"])}
    db.commit()


def execute_run(
    db: Session,
    run_id: UUID,
    *,
    llm_factory: LLMFactory | None = None,
    retriever: Retriever | None = None,
    rewrite_llm_factory: LLMFactory | None = None,
    intent_llm_factory: LLMFactory | None = None,
) -> None:
    """Run one queued run to a terminal state. Idempotent: anything not ``queued`` is left alone."""
    traces: list[TraceHandle] = []
    try:
        _execute_run(db, run_id, llm_factory, retriever, traces, rewrite_llm_factory, intent_llm_factory)
    finally:
        for trace in traces:
            trace.flush()  # after the terminal event, so tracing never delays the user


def _execute_run(
    db: Session,
    run_id: UUID,
    llm_factory: LLMFactory | None,
    retriever: Retriever | None,
    traces: list[TraceHandle],
    rewrite_llm_factory: LLMFactory | None = None,
    intent_llm_factory: LLMFactory | None = None,
) -> None:
    run = db.scalar(select(Run).where(Run.id == run_id).with_for_update())
    if run is None or run.status != "queued":
        return
    if run.cancel_requested:
        if (run.pending_confirmation or {}).get("status") == "confirmed":
            delete_run_checkpoint(str(run.id))
        _finish(db, run, "cancelled", "cancelled", {"reason": "user"}, started=None)
        return
    tenant = db.get(Tenant, run.tenant_id)
    if tenant is None or tenant.status not in SERVING_TENANT_STATUSES:
        if (run.pending_confirmation or {}).get("status") == "confirmed":
            delete_run_checkpoint(str(run.id))
        error = RuntimeFailure("runtime.tenant_unavailable", "企业工作区当前不可用")
        _finish(db, run, "failed", "error", {"code": error.code, "message": error.message}, started=None, error=error)
        return

    started = time.monotonic()
    run.dashboard_organization_id = db.scalar(
        select(Assistant.organization_id).where(
            Assistant.id == run.assistant_id, Assistant.tenant_id == run.tenant_id,
        ).with_for_update(read=True)
    )
    confirmed_state = run.pending_confirmation if run.pending_confirmation and run.pending_confirmation.get("status") == "confirmed" else {}
    resume = bool(confirmed_state)
    run.status = "running"
    run.started_at = datetime.now(UTC)
    db.commit()
    logging_setup.bind(run_id=run.id, tenant_id=run.tenant_id)
    publish_run_event(db, run.id, "running", {}, tenant_id=run.tenant_id)

    buffer = _TokenBuffer(db, run)
    clock = StageClock()
    bind = db.get_bind()
    last_poll = [0.0]
    trace_url: str | None = None
    try:
        dsl = AssistantDSLv1.model_validate(run.config)
        from beework.portal_resource_runtime import PortalRetriever, constrain_dsl, context
        dsl = constrain_dsl(db, run.tenant_id, run.id, dsl)
        if context(db, run.tenant_id, run.id) is not None:
            retriever = PortalRetriever(bind, run, retriever or EngineRetriever())
        llm = llm_factory(run, dsl) if llm_factory else gateway_llm(db, run, dsl)

        def check_stop() -> None:
            now = time.monotonic()
            if now - started > dsl.limits.timeout_seconds:
                raise RunTimedOut(dsl.limits.timeout_seconds)
            if now - last_poll[0] >= CANCEL_POLL_SECONDS:
                last_poll[0] = now
                # Graph nodes run in worker threads while this thread publishes events on ``db``;
                # a Session is not thread safe, so nodes only ever use their own short-lived sessions.
                with Session(bind=bind) as side:
                    if side.scalar(select(Run.cancel_requested).where(Run.id == run.id)):
                        raise RunCancelled

        def resolve_bases(requested: Sequence[UUID]) -> list[KnowledgeBaseRef]:
            # Called from a graph worker thread: own session. The tenant's current rows decide what is searched.
            with Session(bind=bind) as side:
                from beework.portal_resource_runtime import filter_bases
                return filter_bases(side, run.tenant_id, run.id, resolve_knowledge_bases(side, run.tenant_id, list(requested)))

        end_user_id = None
        if run.conversation_id is not None:
            end_user_id = db.scalar(select(Conversation.end_user_id).where(Conversation.id == run.conversation_id))

        def memory_context(query: str) -> list[dict[str, str]]:
            with Session(bind=bind) as side:  # called from a graph worker thread: own session
                from beework.portal_profile_service import memory_allowed_for_end_user

                if not memory_allowed_for_end_user(side, run.tenant_id, end_user_id):
                    return []  # personal memory switched off by the administrator or the employee (T-145)
                return load_memory_context(
                    side, tenant_id=run.tenant_id, end_user_id=end_user_id, assistant_id=run.assistant_id,
                    oc=dsl.oc, query=query,
                )

        final: dict[str, Any] = {}
        redact = get_policy(db, run.tenant_id).redact_pii
        entries = glossary_dictionary(db, run.tenant_id, dsl.oc.glossary)
        rewrite_fn = None
        if dsl.oc.rewrite.enabled and active_steps(dsl.oc.rewrite):
            rewrite_llm: list[BaseChatModel] = []

            def rewrite_fn(query: str, history: list[dict[str, str]]) -> RewriteResult:
                try:
                    if not rewrite_llm:  # built on first use, so a missing key only costs the rewrite
                        rewrite_llm.append((rewrite_llm_factory or gateway_rewrite_llm)(run, dsl) if rewrite_llm_factory else _rewrite_model(bind, run, dsl))
                    return rewrite(query, history, dsl.oc.rewrite, rewrite_llm[0])
                except Exception:
                    logger.warning("Question rewrite unavailable", exc_info=True)
                    return RewriteResult(query=query, failure="error")

        pii_rules = build_policy(db, run.tenant_id, dsl.oc.pii)  # platform and tenant rules are read now, the assistant's from the snapshot

        def guard_tool_output(text: str) -> str:
            """Tool results pass the same output rules as the reply before the model sees them (CAP-054)."""
            outcome = scan(text, pii_rules, "output")
            return outcome.message if outcome.blocked else outcome.text

        fallback_llm = None
        if dsl.fallback_model_alias:
            fallback_dsl = dsl.model_copy(update={"model_alias": dsl.fallback_model_alias})

            def fallback_llm() -> BaseChatModel:
                if llm_factory:
                    return llm_factory(run, fallback_dsl)
                with Session(bind=bind) as side:  # called from a graph worker thread: own session
                    return gateway_llm_for(side, run.tenant_id, run.environment, fallback_dsl, run_metadata(run))
        short_term = dsl.oc.memory.short_term  # OC-020: the window in rounds (a round is a question and its answer) and its token budget
        history = history_for_run(db, run, short_term.window_rounds * 2, max_tokens=short_term.max_tokens) if short_term.enabled and dsl.limits.history_messages > 0 else []  # history_messages=0 still switches history off
        redactor = make_redactor(pii_rules)
        with trace_run(run.id, metadata=run_metadata(run), redact=redact, redactor=redactor) as trace:
            logging_setup.bind(trace_id=trace.trace_id)
            trace_url = trace.trace_url
            traces.append(trace)
            tool_runtime = None
            if dsl.tools.mounts:  # what the agent mounted and ticked, through the controlled executor; one span per call
                last_call_index = db.scalar(
                    select(func.max(ToolInvocation.call_index)).where(
                        ToolInvocation.tenant_id == run.tenant_id, ToolInvocation.run_id == run.id,
                    )
                ) or 0
                call_index_start = max(last_call_index, int(confirmed_state.get("call_index") or 0))
                tool_runtime = ToolRuntime(
                    bind, dsl, tenant_id=run.tenant_id, run_id=run.id, assistant_id=run.assistant_id,
                    conversation_id=run.conversation_id,
                    end_user=str(end_user_id) if end_user_id else None, guard_output=guard_tool_output, span=trace.span,
                    environment=run.environment, check_stop=check_stop, clock=clock, max_calls=dsl.limits.max_tool_calls,
                    deadline=started + dsl.limits.timeout_seconds, resumable=run.source in ("portal", "debug", "test"),
                    call_index_start=call_index_start,
                )
            intent_runtime = None
            if dsl.oc.intent.enabled or dsl.knowledge.bases:  # L2 (T-161), or just the FAQ-first answer of the mounted knowledge bases
                intent_runtime = _intent_runtime(
                    bind, run, dsl, trace=trace, check_stop=check_stop, guard=guard_tool_output,
                    end_user=str(end_user_id) if end_user_id else None, llm_factory=intent_llm_factory, retriever=retriever or EngineRetriever(),
                    deadline=started + dsl.limits.timeout_seconds,
                )
            component_runtime = _component_runtime(bind, run) if dsl.oc.components.enabled else None
            components_on = active(dsl.oc.components, component_runtime)
            retry_components = None
            if components_on and dsl.oc.components.on_invalid == "retry":
                def retry_components(state, previous: str, problems: list[str]):
                    """OC-071 “重试一次”: the model sees what was wrong and answers again; the answer is judged like the first."""
                    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

                    messages = [
                        SystemMessage(content=_system_prompt(dsl, state, components=component_runtime.prompt(dsl.oc.components))),
                        HumanMessage(content=state["input"]), AIMessage(content=previous),
                        HumanMessage(content="上一条回复里的组件 JSON 不符合要求：" + "；".join(problems) + "。请重新给出完整回复，组件 JSON 必须严格符合 schema。"),
                    ]
                    try:
                        reply = llm.invoke(messages, config={"callbacks": trace.callbacks})
                    except Exception:  # noqa: BLE001 — a failed retry only means the first answer is degraded
                        logger.warning("Component retry failed", exc_info=True)
                        return None, {"input": None, "output": None}
                    meta = getattr(reply, "usage_metadata", None) or {}
                    return str(reply.content or ""), {"input": meta.get("input_tokens"), "output": meta.get("output_tokens")}

            can_pause = run.source in ("portal", "debug", "test") and bool(dsl.tools.mounts)
            checkpoint_context = postgres_checkpointer() if can_pause else nullcontext(None)
            pending_confirmation = None
            with checkpoint_context as checkpointer:
                graph = compile_assistant(
                    dsl,
                    RuntimeDeps(
                        llm=llm,
                        retriever=retriever or EngineRetriever(),
                        tenant_id=run.tenant_id,
                        resolve_bases=resolve_bases,
                        check_stop=check_stop,
                        callbacks=trace.callbacks,
                        span=trace.span,
                        clock=clock,
                        memory=memory_context,
                        pii_rules=pii_rules,
                        hold_output=holds_output(pii_rules) or components_on,
                        components=component_runtime,
                        retry_components=retry_components,
                        dictionary=entries,
                        rewrite=rewrite_fn,
                        tools=tool_runtime,
                        fallback_llm=fallback_llm,
                        routing=intent_runtime,
                        redact_confirmation=lambda payload: redact_data(payload, redactor),
                    ),
                    checkpointer=checkpointer,
                )
                graph_config = {"configurable": {"thread_id": str(run.id)}} if checkpointer is not None else {}
                graph_input = Command(resume=True) if resume else {
                    "input": (run.input or {}).get("message", ""), "history": history,
                }
                try:
                    for mode, payload in graph.stream(
                        graph_input, config=graph_config, stream_mode=["custom", "values"],
                    ):
                        if mode == "custom":
                            if payload.get("type") == "token":
                                buffer.add(payload["text"])
                            else:
                                buffer.flush()
                                publish_run_event(db, run.id, "step", payload, tenant_id=run.tenant_id)
                            check_stop()
                        else:
                            final = payload
                    if checkpointer is not None:
                        snapshot = graph.get_state(graph_config)
                        interrupted = any(task.interrupts for task in snapshot.tasks)
                        if interrupted:
                            pending_confirmation = snapshot.values.get("confirmation")
                            if pending_confirmation is None:
                                raise RuntimeFailure("runtime.checkpoint_invalid", "确认中断缺少可恢复状态")
                        else:
                            checkpointer.delete_thread(str(run.id))
                except BaseException:
                    if checkpointer is not None:
                        checkpointer.delete_thread(str(run.id))
                    raise
            if pending_confirmation is not None:
                buffer.flush()
                _pause_for_confirmation(
                    db, run, pending_confirmation, previous=run.pending_confirmation or {},
                )
                return
        buffer.flush()
    except RunCancelled:
        buffer.flush()
        _finish(db, run, "cancelled", "cancelled", {"reason": "user"}, started=started, trace_url=trace_url, timings=clock)
        return
    except Exception as exc:
        if resume:
            delete_run_checkpoint(str(run.id))
        db.rollback()
        run = db.get(Run, run_id)
        failure = classify_error(exc)
        _finish(
            db, run, "failed", "error",
            {"code": failure.code, "message": failure.message, "stage": failure.stage},
            started=started, error=failure, trace_url=trace_url, timings=clock,
        )
        return

    usage = final.get("usage") or {"input": None, "output": None}
    citations = [
        {
            "document_name": c["document_name"], "chunk_id": c["chunk_id"], "snippet": c["text"][:200],
            "kind": c.get("kind", "document"), "kb_name": c.get("kb_name", ""), "score": round(c.get("score", 0), 4),
        }
        for c in final.get("context", [])
    ]
    retrieval = {"mode": final.get("retrieval_mode", "none"), "citations": citations}
    pii = {"hits": final.get("pii_hits", []), "failures": final.get("pii_failures", []), "blocked": bool(final.get("blocked"))}
    glossary = final.get("stage_info") or {}
    route = final.get("route_info") or {}
    widgets = final.get("widgets") or []
    faq_documents = [c.get("document_id", "") for c in final.get("context", []) if c.get("kind") == "faq"]
    for action in sorted({str(h.get("action")) for h in final.get("pii_hits", []) if h.get("action") in ("block", "flag")}):  # T-088: a guardrail that stopped or flagged something
        emit_event(db, run.tenant_id, "guardrail.triggered", {"run_id": str(run.id), "assistant_id": str(run.assistant_id), "action": action})
    run.tokens_in, run.tokens_out = usage.get("input"), usage.get("output")
    run.retrieval_mode = retrieval["mode"]
    text = final.get("text", "")
    latency_ms = int((time.monotonic() - started) * 1000)
    message_id = None
    if run.conversation_id is not None:
        conversation = db.scalar(
            select(Conversation).where(Conversation.id == run.conversation_id).with_for_update()
        )
        if conversation is not None:
            reply_message = append_message(
                db, conversation, "assistant", text,
                run_id=run.id, trace_id=trace_url.rsplit("/", 1)[-1] if trace_url else None, citations=citations,
                generator=dsl.model_alias,
            )
            message_id = str(reply_message.id)  # T-080: the visitor rates this message (赞 / 踩) by id
            conversation.tokens += (usage.get("input") or 0) + (usage.get("output") or 0)
    if faq_documents:
        record_faq_hits(db, run.tenant_id, run.id, faq_documents)
    _finish(
        db, run, "succeeded", "done",
        {"text": text, "usage": usage, "retrieval": retrieval, "latency_ms": latency_ms, "trace_url": trace_url, "pii": pii, "query": glossary, "route": route, "widgets": widgets, "message_id": message_id},
        started=started, output={"text": text, "usage": usage, "retrieval": retrieval, "pii": pii, "query": glossary, "route": route, "widgets": widgets, "components": (final.get("component_info") or {}).get("blocks", [])}, trace_url=trace_url,
        timings=clock,
    )

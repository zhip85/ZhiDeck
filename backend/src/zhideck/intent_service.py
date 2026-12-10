"""L2 intent judgement around the database (T-161): the agent's scope and candidates from the capability registry (T-160), the executor
calls of path A, FAQ answers, and the conversation state a Dify Chatflow leaves behind.

Nothing outside the agent's scope is ever a candidate, a rule target or a call: the scope is what the agent mounted and ticked."""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from zhideck import capability_registry as registry
from zhideck.models.capability_registry import CapabilityEntry
from zhideck.models.faq import Faq
from zhideck.models.runtime import Run
from zhideck.runtime.dsl import AssistantDSLv1, KnowledgeBaseRef
from zhideck.runtime.intent import Candidate, FaqAnswer
from zhideck.runtime.retrieval import RetrievedChunk, Retriever


def faq_direct_decision(ref: KnowledgeBaseRef, hits: list[RetrievedChunk]) -> tuple[bool, str]:
    """Whether the FAQ hits (best first, already at least the engine's cut) answer directly, and the reason when they do not."""
    if not hits:
        return False, "no_faq_hits"
    threshold = ref.faq_threshold if ref.faq_threshold is not None else ref.threshold
    passing = [hit for hit in hits if hit.score >= threshold]
    if not passing:
        return False, "below_threshold"
    if len(passing) > 1 and passing[0].score - passing[1].score < ref.faq_margin:
        return False, "margin_too_small"
    return True, "direct_answer"


def faq_answer(bind: Any, tenant_id: UUID, target: Candidate, query: str, retriever: Retriever) -> FaqAnswer | None:
    """Probe only published FAQ data, through the engine, without invoking a tool or a model."""
    from zhideck.knowledge_mounts import resolve_knowledge_bases

    with Session(bind=bind) as db:
        refs = resolve_knowledge_bases(db, tenant_id, [UUID(target.source_id)])
    ref = refs[0] if refs else None
    if ref is None or not ref.faq_dataset_id:
        return None
    hits = [c for c in retriever.retrieve(
        tenant_id=tenant_id, query=query, bases=[ref.model_copy(update={"dataset_id": None})], top_k=3,
    ).chunks if c.kind == "faq"]
    direct, _reason = faq_direct_decision(ref, hits)
    if not direct:
        return None
    best = hits[0]
    with Session(bind=bind) as db:
        row = faq_for_document(db, tenant_id, best.document_id)
        answer = row.answer if row is not None else None
    if not answer:
        return None
    return FaqAnswer(answer, {
        "document_name": best.document_name, "chunk_id": best.chunk_id, "text": best.text, "score": best.score, "kind": "faq",
        "kb_name": best.kb_name, "document_id": best.document_id,
    })


def tool_name_for(entry: CapabilityEntry) -> str:
    """The executor tool (T-071) that calls an entry. Sub-agents are called as ``agent:{id}``, Dify applications as ``connection:{id}``."""
    if entry.kind == "mcp_tool":
        return f"mcp:{entry.source_id}:{entry.identifier}"
    if entry.kind == "api_tool":
        return f"api:{entry.source_id}:{entry.identifier}"
    if entry.kind == "skill":
        return f"skill:{entry.source_id}"
    if entry.kind in ("dify_chatflow", "dify_workflow"):
        return f"connection:{entry.source_id}"
    if entry.kind == "agent":
        return f"agent:{entry.source_id}"
    return ""  # a knowledge base is not called as a tool


def candidate_of(entry: CapabilityEntry, score: float = 0.0) -> Candidate:
    return Candidate(
        id=str(entry.id), kind=entry.kind, name=entry.name, description=entry.description, intent_description=entry.intent_description,
        examples=tuple(entry.intent_examples or []), direct=entry.direct_enabled, writes=entry.writes, input_schema=entry.input_schema or {},
        recall_score=score, source_id=str(entry.source_id), tool=tool_name_for(entry), direct_output=entry.direct_output,
    )


def config_from_dsl(dsl: AssistantDSLv1) -> dict[str, Any]:
    """The registry's view of a frozen DSL: what the agent mounted (the DSL only carries sub-agent mounts while collaboration is on),
    the tools ticked per mount, and its knowledge bases."""
    mounts: dict[str, list[str]] = {}
    settings: dict[str, dict[str, Any]] = {}
    for mount in dsl.tools.mounts:
        mounts.setdefault(mount.kind, []).append(str(mount.capability_id))
        settings[str(mount.capability_id)] = {"tools": list(mount.tools)}
    if dsl.knowledge.bases:
        mounts["kb"] = [str(base.kb_id) for base in dsl.knowledge.bases]
    return {"mounts": mounts, "mount_settings": settings, "multi_agent": {"enabled": bool(mounts.get("agent"))}}


@dataclass
class Scope:
    """What the agent can see, read once per run."""

    entries: dict[str, CapabilityEntry]  # id -> entry (available ones only)

    def callable_by_id(self) -> dict[str, Candidate]:
        """What a priority rule may target and path A may call: directly enabled, available and not a write (a write needs the user's
        confirmation, which only the planner can ask for)."""
        return {i: candidate_of(e) for i, e in self.entries.items() if e.direct_enabled and not e.writes and e.kind != "kb"}


def load_scope(db: Session, tenant_id: UUID, config: dict[str, Any]) -> Scope:
    return Scope(entries={str(item.entry.id): item.entry for item in registry.visible_entries(db, tenant_id, config)})


def build_candidates(db: Session, tenant_id: UUID, config: dict[str, Any], scope: Scope, query: str, k: int) -> list[Candidate]:
    """The candidates the classifier sees. A small scope goes to the classifier whole (a paraphrase that shares no word with a
    description would otherwise be lost to the keyword recall); a large one is narrowed to the best ``k`` of the recall."""
    ranked = registry.recall(db, tenant_id, config, query, k=50)
    scores = {str(item.entry.id): item.score for item in ranked}
    if len(scope.entries) <= 2 * k:
        chosen = sorted(scope.entries.values(), key=lambda e: (-scores.get(str(e.id), 0.0), e.name.lower(), str(e.id)))
    else:
        chosen = [item.entry for item in ranked if str(item.entry.id) in scope.entries][:k]
    return [candidate_of(entry, scores.get(str(entry.id), 0.0)) for entry in chosen]


def load_pending(db: Session, run: Run) -> str | None:
    """The registry entry id of a Chatflow that is waiting for this conversation's next message (T-163): recorded in the previous run's
    ``route.pending`` and kept alive by the connection — sticky, still usable, its Dify conversation bound and not idle for too long,
    and the new message not an exit word (an exit word closes the binding). Only the immediately preceding run counts."""
    from zhideck.flow_connection_service import sticky_connection
    from zhideck.models.capability_registry import CapabilityEntry

    if run.conversation_id is None:
        return None
    previous = db.scalar(
        select(Run).where(
            Run.conversation_id == run.conversation_id, Run.id != run.id, Run.status == "succeeded", Run.created_at <= run.created_at
        ).order_by(Run.created_at.desc(), Run.id.desc()).limit(1)
    )
    pending = ((previous.output or {}).get("route") or {}).get("pending") if previous is not None else None
    if not (isinstance(pending, dict) and pending.get("entry_id")):
        return None
    try:
        entry = db.get(CapabilityEntry, UUID(str(pending["entry_id"])))
    except ValueError:
        return None
    if entry is None or entry.kind != "dify_chatflow":
        return None
    text = str((run.input or {}).get("message") or "")
    conn = sticky_connection(db, run.tenant_id, entry.source_id, run.conversation_id, text)
    db.commit()  # an exit word closed the binding
    return str(entry.id) if conn is not None else None


def faq_for_document(db: Session, tenant_id: UUID, document_id: str) -> Faq | None:
    if not document_id:
        return None
    return db.scalar(select(Faq).where(Faq.tenant_id == tenant_id, Faq.engine_document_id == document_id, Faq.status == "published", Faq.deleted_at.is_(None)))

"""Long-term end-user memory (T-056a): write after a conversation ends, read into the ``memory`` stage.

Retrieval is behind ``MemoryRetriever``. v1 ranks PostgreSQL-filtered candidates by keyword overlap
(word + CJK character bigrams) times a time decay, in the application: PostgreSQL's built-in full-text
search cannot segment Chinese. It never uses a vector store and nothing is written to the knowledge engine.
Everything is keyed by tenant + end user, so memory never crosses tenants or users.
"""

import json
import logging
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, NoReturn, Protocol
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import delete, false, func, select
from sqlalchemy.orm import Session

from zhideck.models import AuditEvent
from zhideck.models.conversations import Conversation, Message
from zhideck.models.memory import EndUserMemory
from zhideck.models.runtime import Run
from zhideck.pii import redact_text
from zhideck.runtime.oc import OCConfig

logger = logging.getLogger(__name__)

FILE_LABELS = {"profile": "UserProfile", "memory": "UserMemory", "tools": "Tools", "session": "Session"}
INJECTION_ORDER = ("profile", "memory", "tools", "session")  # PRD 3.6.4 priority order
MAX_TOOL_ENTRIES = 5
CANDIDATE_LIMIT = 200
DECAY_HALF_LIFE_DAYS = 30.0
RECENCY_BASELINE = 0.2  # score of an entry that shares no word with the query: recency alone orders those
MAX_ENTRY_CHARS = 500
MAX_ENTRIES_PER_FILE = 10


@dataclass(frozen=True)
class MemoryItem:
    file: str
    text: str
    score: float


def memory_tier(db: Session, tenant_id: UUID) -> str:
    """What the tenant's plan allows (PLT-081): ``short`` (the conversation window only), ``short_long`` (also long-term memory), or
    ``all_cross_assistant`` (also a UserProfile shared by every assistant of the tenant)."""
    from zhideck.entitlements import entitlement_value

    value = entitlement_value(db, tenant_id, "memory")
    return value if value in ("short", "short_long", "all_cross_assistant") else "short"


class MemoryRetriever(Protocol):
    def retrieve(
        self,
        db: Session,
        *,
        tenant_id: UUID,
        end_user_id: UUID,
        assistant_id: UUID,
        file: str,
        query: str,
        top_k: int,
        now: datetime,
        share_profile: bool = True,
    ) -> list[MemoryItem]: ...


_WORD = re.compile(r"[a-z0-9]+")
_CJK = re.compile(r"[一-鿿]+")


def _terms(text: str) -> set[str]:
    lowered = text.lower()
    terms = set(_WORD.findall(lowered))
    for run in _CJK.findall(lowered):
        terms.update(run[i : i + 2] for i in range(len(run) - 1))
        if len(run) == 1:
            terms.add(run)
    return terms


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


class KeywordMemoryRetriever:
    """Keyword-overlap relevance with exponential time decay; entries without overlap still rank by recency."""

    def retrieve(
        self,
        db: Session,
        *,
        tenant_id: UUID,
        end_user_id: UUID,
        assistant_id: UUID,
        file: str,
        query: str,
        top_k: int,
        now: datetime,
        share_profile: bool = True,
    ) -> list[MemoryItem]:
        statement = select(EndUserMemory).where(
            EndUserMemory.tenant_id == tenant_id,
            EndUserMemory.end_user_id == end_user_id,
            EndUserMemory.file == file,
        )
        if file == "profile":
            # shared across assistants — but only while the plan allows sharing; an assistant's own profile entries are always its own
            statement = statement.where(
                (EndUserMemory.assistant_id == assistant_id) | (EndUserMemory.assistant_id.is_(None) if share_profile else false())
            )
        else:
            statement = statement.where(EndUserMemory.assistant_id == assistant_id)  # assistant private
        rows = list(
            db.scalars(
                statement.order_by(EndUserMemory.created_at.desc()).limit(CANDIDATE_LIMIT)
            )
        )
        query_terms = _terms(query)
        items = []
        for row in rows:
            if row.expires_at is not None and _aware(row.expires_at) <= now:
                continue
            overlap = len(query_terms & _terms(row.content)) / (math.sqrt(len(query_terms)) or 1.0)
            age_days = max(0.0, (now - _aware(row.created_at)).total_seconds() / 86400)
            decay = 0.5 ** (age_days / DECAY_HALF_LIFE_DAYS)
            items.append(MemoryItem(file=file, text=row.content, score=(RECENCY_BASELINE + overlap) * decay))
        items.sort(key=lambda item: item.score, reverse=True)
        return items[:top_k]


def load_memory_context(
    db: Session,
    *,
    tenant_id: UUID,
    end_user_id: UUID | None,
    assistant_id: UUID,
    oc: OCConfig,
    query: str,
    retriever: MemoryRetriever | None = None,
    now: datetime | None = None,
) -> list[dict[str, str]]:
    """Memory snippets to inject, in priority order, honouring the assistant's OC memory settings."""
    long_term = oc.memory.long_term
    if end_user_id is None or not long_term.enabled:
        return []
    tier = memory_tier(db, tenant_id)
    if tier == "short":
        return []  # the standard plan has the conversation window only
    retriever = retriever or KeywordMemoryRetriever()
    current = now or datetime.now(UTC)
    files = {
        "profile": long_term.user_profile if long_term.user_profile.subscribe_enabled else None,
        "memory": long_term.user_memory,
        "tools": long_term.tools,
        "session": long_term.session,
    }
    context: list[dict[str, str]] = []
    for file in INJECTION_ORDER:
        settings = files[file]
        if settings is None or not settings.enabled:
            continue
        for item in retriever.retrieve(
            db,
            tenant_id=tenant_id,
            end_user_id=end_user_id,
            assistant_id=assistant_id,
            file=file,
            query=query,
            top_k=settings.top_k,
            now=current,
            **({"share_profile": tier == "all_cross_assistant"} if file == "profile" else {}),
        ):
            context.append({"file": FILE_LABELS[file], "text": item.text})
    return context


# ---------------------------------------------------------------------------
# Writing.
# ---------------------------------------------------------------------------


def _clean(text: Any) -> str:
    return redact_text(str(text).strip())[:MAX_ENTRY_CHARS]  # memory is always redacted before it is stored


def _replace_entries(
    db: Session,
    conversation: Conversation,
    file: str,
    entries: Sequence[tuple[str | None, str]],
    *,
    assistant_id: UUID | None,
    retention_days: int,
    now: datetime,
) -> int:
    """Replace what this conversation previously wrote to ``file`` (idempotent re-extraction)."""
    db.execute(
        delete(EndUserMemory).where(
            EndUserMemory.tenant_id == conversation.tenant_id,
            EndUserMemory.source_conversation_id == conversation.id,
            EndUserMemory.file == file,
        )
    )
    written = 0
    for entry_type, text in entries[:MAX_ENTRIES_PER_FILE]:
        if not text:
            continue
        _append_entry(db, conversation, file, entry_type, text, assistant_id=assistant_id, retention_days=retention_days, now=now)
        written += 1
    return written


RECONCILE_PROMPT = (
    "你是记忆整理器。下面有“已有记忆”（带编号）和“新抽取的候选”。逐条决定候选怎么处理，只输出一个 JSON 对象，不要输出其他文字：\n"
    '{"ops": [{"op": "add", "candidate": 1}, {"op": "update", "candidate": 2, "id": 3, "text": "合并后的完整表述"}, '
    '{"op": "none", "candidate": 3}, {"op": "delete", "id": 4}]}\n'
    "规则：\n"
    "- add：已有记忆里没有这件事，原样新增候选。\n"
    "- update：已有记忆说的是同一件事，但候选更新、更准确或更完整；给出合并后的完整文本，替换该条已有记忆。\n"
    "- none：已有记忆已经覆盖了候选，或候选不值得记。\n"
    "- delete：已有记忆被候选明确推翻且没有可合并的新说法时才删除（通常用 update 代替）。\n"
    "- 只在候选与已有记忆明确矛盾或重复时才 update / delete / none；已有记忆没被提到不代表过时，绝不要因此删除。\n"
    "- 每个候选必须恰有一条处理（add / update / none），delete 另外按需追加。\n"
    "- “意思相同”就算重复，措辞、语气词、标点不同不影响：已有“用户习惯晚上开会”，候选“用户一般在晚上开会” → none。\n"
    "- 同一件事有了新的状态：已有“用户住在北京”，候选“用户搬到上海了” → update，text 写“用户住在上海（原先在北京）”。"
)
MAX_EXISTING_FOR_RECONCILE = 20


def _existing_for_reconcile(
    db: Session, conversation: Conversation, file: str, candidate_texts: Sequence[str], *, assistant_id: UUID | None, now: datetime
) -> list[EndUserMemory]:
    """The user's current memories of one file that a new candidate could repeat or contradict: the most relevant ones plus the newest."""
    statement = select(EndUserMemory).where(
        EndUserMemory.tenant_id == conversation.tenant_id,
        EndUserMemory.end_user_id == conversation.end_user_id,
        EndUserMemory.file == file,
        EndUserMemory.assistant_id.is_(None) if assistant_id is None else EndUserMemory.assistant_id == assistant_id,
    )
    rows = [
        r for r in db.scalars(statement.order_by(EndUserMemory.created_at.desc()).limit(CANDIDATE_LIMIT))
        if r.expires_at is None or _aware(r.expires_at) > now
    ]
    wanted = _terms(" ".join(candidate_texts))
    rows.sort(key=lambda r: (len(wanted & _terms(r.content)), _aware(r.created_at)), reverse=True)
    return rows[:MAX_EXISTING_FOR_RECONCILE]


def _parse_ops(raw: str) -> list[dict[str, Any]]:
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("记忆整理结果不是 JSON")
    parsed = json.loads(raw[start : end + 1])
    ops = parsed.get("ops")
    if not isinstance(ops, list):
        raise ValueError("记忆整理结果缺少 ops")
    return [op for op in ops if isinstance(op, dict)]


def _write_with_reconcile(
    db: Session,
    conversation: Conversation,
    file: str,
    candidates: Sequence[tuple[str | None, str]],
    *,
    llm: BaseChatModel,
    assistant_id: UUID | None,
    retention_days: int,
    now: datetime,
) -> int:
    """Write the candidates of one file after comparing them with what the user already has (T-056): a repeat is dropped, a newer
    statement of the same thing replaces the old entry, a contradicted entry is removed. Re-running for the same conversation gives the
    same result: its own earlier additions are removed first, and an update or delete already applied finds nothing left to change.
    If the comparison itself fails, the candidates are written as they are (the T-056a behaviour)."""
    kept = [(kind, text) for kind, text in candidates[:MAX_ENTRIES_PER_FILE] if text]  # numbered 1..n in the prompt, so types must follow this list
    texts = [text for _, text in kept]
    db.execute(
        delete(EndUserMemory).where(
            EndUserMemory.tenant_id == conversation.tenant_id, EndUserMemory.source_conversation_id == conversation.id, EndUserMemory.file == file,
        )
    )
    if not texts:
        return 0
    existing = _existing_for_reconcile(db, conversation, file, texts, assistant_id=assistant_id, now=now)
    if not existing:
        return _replace_entries(db, conversation, file, kept, assistant_id=assistant_id, retention_days=retention_days, now=now)
    listing = "\n".join(f"{i}. {row.content}" for i, row in enumerate(existing, start=1))
    wanted = "\n".join(f"{i}. {text}" for i, text in enumerate(texts, start=1))
    try:
        answer = llm.invoke([("system", RECONCILE_PROMPT), ("human", f"已有记忆：\n{listing}\n\n新抽取的候选：\n{wanted}")])
        ops = _parse_ops(answer.content if isinstance(answer.content, str) else "")
    except Exception:  # noqa: BLE001 — an unusable answer must not lose what was extracted
        logger.warning("Memory reconcile failed; writing the candidates as they are", exc_info=True)
        return _replace_entries(db, conversation, file, kept, assistant_id=assistant_id, retention_days=retention_days, now=now)

    def index(value: Any, size: int) -> int | None:
        return value if type(value) is int and 1 <= value <= size else None

    handled: set[int] = set()
    touched: set[int] = set()  # an existing row is changed at most once per comparison
    written = 0
    try:
        with db.begin_nested():  # a savepoint: a failure undoes only this comparison, not the other files of the extraction
            for op in ops[: MAX_ENTRIES_PER_FILE * 3]:
                kind = op.get("op")
                number = index(op.get("candidate"), len(texts))
                target = index(op.get("id"), len(existing))
                row = existing[target - 1] if target is not None and target not in touched else None
                if kind == "delete" and row is not None:
                    db.delete(row)
                    touched.add(target)
                elif kind == "update" and row is not None and number is not None and number not in handled:
                    text = _clean(op.get("text") or texts[number - 1])
                    if text:
                        row.content = text
                        row.expires_at = now + timedelta(days=retention_days)  # said again: the retention clock restarts
                        row.source_conversation_id = None  # merged from several conversations: re-extracting one of them must not delete it
                        touched.add(target)
                        handled.add(number)
                elif kind == "add" and number is not None and number not in handled:
                    written += _append_entry(db, conversation, file, kept[number - 1][0], texts[number - 1], assistant_id=assistant_id, retention_days=retention_days, now=now)
                    handled.add(number)
                elif kind == "none" and number is not None:
                    handled.add(number)
            for number, (entry_type, text) in enumerate(kept, start=1):  # a candidate the model did not mention is kept rather than lost
                if number not in handled:
                    written += _append_entry(db, conversation, file, entry_type, text, assistant_id=assistant_id, retention_days=retention_days, now=now)
    except Exception:  # noqa: BLE001 — a half-applied comparison falls back to the plain write
        logger.warning("Memory reconcile could not be applied; writing the candidates as they are", exc_info=True)
        return _replace_entries(db, conversation, file, kept, assistant_id=assistant_id, retention_days=retention_days, now=now)
    return written


def _append_entry(
    db: Session, conversation: Conversation, file: str, entry_type: str | None, text: str, *, assistant_id: UUID | None, retention_days: int, now: datetime
) -> int:
    db.add(
        EndUserMemory(
            tenant_id=conversation.tenant_id, end_user_id=conversation.end_user_id, assistant_id=assistant_id, file=file, type=entry_type,
            content=text, source_conversation_id=conversation.id, expires_at=now + timedelta(days=retention_days), created_at=now,
        )
    )
    return 1


EXTRACTION_PROMPT = (
    "你是对话记忆抽取器。阅读下面的对话，只输出一个 JSON 对象，不要输出其他文字：\n"
    '{"user_memory": [{"type": "preference|history|fact", "text": "..."}],\n'
    ' "profile": [{"text": "..."}],\n'
    ' "session_summary": "..."}\n'
    "user_memory：关于用户的稳定偏好(preference)、场景行为历史(history)或临时事实(fact)；"
    "profile：用户的身份画像（称呼、角色、所在行业等，不要写入联系方式）；"
    "user_memory 和 profile 各最多 4 条，每条不超过 80 字。"
    "session_summary：本次会话的一两句摘要，不超过 160 字。没有内容的字段给空数组或空字符串。"
)
EXTRACTION_MAX_TOKENS = 1536
_FORMAT_CORRECTION = "请重新抽取，只返回符合上述字段和类型的单个完整 JSON 对象。"
_LENGTH_CORRECTION = "请重新抽取，只返回一个完整 JSON 对象。两组各最多 2 条，每条不超过 50 字，摘要不超过 80 字。"


class _ProfileEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    text: str


class _MemoryEntry(_ProfileEntry):
    type: Literal["preference", "history", "fact"]


class _Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    user_memory: list[_MemoryEntry] = Field(default_factory=list)
    profile: list[_ProfileEntry] = Field(default_factory=list)
    session_summary: str = ""


class _ExtractionFailure(ValueError):
    def __init__(self, category: str) -> None:
        self.category = category
        super().__init__(f"记忆抽取 JSON 失败（{category}）")


def _extraction_text(content: str | list[str | dict]) -> str:
    if isinstance(content, str):
        return content
    parts = []
    for block in content:
        if isinstance(block, str):
            parts.append(block)
        elif block.get("type") in ("text", "output_text") and isinstance(block.get("text"), str):
            parts.append(block["text"])
    return "".join(parts)


def _reject_json_constant(_constant: str) -> NoReturn:
    raise _ExtractionFailure("invalid_json")


_JSON_CONTAINER_DELIMITER = re.compile(r"[\[\]{}]")
_BRACED_PROSE = re.compile(r'\{[^\[\]{}":\\]+\}')
_SQUARE_PROSE_TOKEN = re.compile(r'\[|\]|[^\[\]{}":\\]+')


def _square_prose_end(raw: str, start: int) -> int | None:
    # Stop before JSON object or string syntax, even inside nested brackets.
    depth = 1
    offset = start + 1
    while token := _SQUARE_PROSE_TOKEN.match(raw, offset):
        offset = token.end()
        if token[0] == "[":
            depth += 1
        elif token[0] == "]":
            depth -= 1
            if depth == 0:
                return offset
    return None


def _json_container_boundary(raw: str, decoder: json.JSONDecoder, offset: int = 0) -> re.Match[str] | None:
    while boundary := _JSON_CONTAINER_DELIMITER.search(raw, offset):
        start = boundary.start()
        if boundary[0] == "[":
            prose_end = _square_prose_end(raw, start)
        else:
            prose = _BRACED_PROSE.match(raw, start)
            prose_end = prose.end() if prose else None
        if prose_end is None or not any(char.isalpha() for char in raw[start:prose_end]):
            return boundary
        try:
            # A span such as [true] can still be a JSON container.
            decoder.raw_decode(raw, start)
        except json.JSONDecodeError:
            offset = prose_end
        else:
            return boundary
    return None


def _extraction_object(raw: str) -> dict[str, Any]:
    raw = raw.strip(" \t\r\n")
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", raw, flags=re.IGNORECASE | re.DOTALL)
    start = 0
    decoder = json.JSONDecoder(parse_constant=_reject_json_constant)
    if fence:
        raw = fence[1]
    strict = bool(fence) or raw.startswith(("{", '"'))

    try:
        try:
            value = decoder.decode(raw)
        except json.JSONDecodeError:
            if strict:
                raise
        else:
            if isinstance(value, dict):
                return value
            if strict:
                raise _ExtractionFailure("invalid_json")

        # Stop at the first JSON container boundary, even if decoding it fails.
        # Scanning past it could recover a child from a malformed object or array.
        boundary = _json_container_boundary(raw, decoder)
        if not boundary or boundary[0] != "{":
            raise _ExtractionFailure("invalid_json")
        start = boundary.start()
        value, end = decoder.raw_decode(raw, start)
        if _json_container_boundary(raw, decoder, end):
            raise _ExtractionFailure("invalid_json")
    except json.JSONDecodeError as exc:
        truncated = raw[start:start + 1] == "{" and (
            not raw[exc.pos:].strip() or exc.msg == "Unterminated string starting at"
        )
        raise _ExtractionFailure("truncated" if truncated else "invalid_json") from None
    return value


def _validate_extraction(answer: AIMessage, text: str) -> _Extraction:
    reason = answer.response_metadata.get("finish_reason")
    if reason in ("content_filter", "refusal") or answer.additional_kwargs.get("refusal") or (
        isinstance(answer.content, list)
        and any(isinstance(block, dict) and block.get("type") == "refusal" for block in answer.content)
    ):
        raise _ExtractionFailure("refusal")
    if reason == "length":
        raise _ExtractionFailure("truncated")
    try:
        data = _extraction_object(text)
    except _ExtractionFailure:
        raise
    except (ValueError, RecursionError):
        raise _ExtractionFailure("invalid_json") from None
    if not data:
        raise _ExtractionFailure("invalid_schema")
    try:
        return _Extraction.model_validate(data)
    except ValidationError:
        # The Pydantic exception contains input values, including the extracted memories.
        raise _ExtractionFailure("invalid_schema") from None


def _extract_with_retry(llm: BaseChatModel, run: Run, conversation_id: UUID, transcript: str) -> _Extraction:
    model_alias = getattr(llm, "model_name", None) or (run.config or {}).get("model_alias")
    # Put JSON mode on the LiteLLM request while keeping the plain Chat Completions response.
    # The SDK's structured parsing would raise on length/content_filter before we read the metadata.
    # LiteLLM's drop_params remains in charge of unsupported options on each routed model.
    extra_body = {**(getattr(llm, "extra_body", None) or {}), "response_format": {"type": "json_object"}}
    prompt = EXTRACTION_PROMPT
    for attempt in range(2):
        answer = None
        text = ""
        try:
            answer = llm.invoke(
                [("system", prompt), ("human", transcript)],
                extra_body=extra_body, stream=False, temperature=0, max_tokens=EXTRACTION_MAX_TOKENS,
            )
        except Exception:
            # An upstream exception can include the provider response or echoed request.
            failure = _ExtractionFailure("gateway_error")
        else:
            text = _extraction_text(answer.content)
            try:
                return _validate_extraction(answer, text)
            except _ExtractionFailure as exc:
                failure = exc
        metadata = answer.response_metadata if answer is not None else {}
        usage = (answer.usage_metadata or {}) if answer is not None else {}
        logger.warning(
            "Memory extraction failed conversation_id=%s run_id=%s requested_model=%s response_model=%s "
            "content_type=%s content_length=%s finish_reason=%s output_tokens=%s category=%s",
            conversation_id, run.id, model_alias, metadata.get("model_name") or metadata.get("model"),
            type(answer.content).__name__ if answer is not None else None, len(text),
            metadata.get("finish_reason"), usage.get("output_tokens"), failure.category,
        )
        if attempt or failure.category in ("gateway_error", "refusal"):
            raise failure from None
        correction = _LENGTH_CORRECTION if failure.category == "truncated" else _FORMAT_CORRECTION
        prompt = f"{EXTRACTION_PROMPT}\n{correction}"
    raise AssertionError("extraction attempt loop exhausted")


def _transcript(db: Session, conversation: Conversation) -> str:
    messages = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id, Message.role.in_(("user", "assistant", "human_agent")))
            .order_by(Message.seq.desc())
            .limit(40)
        )
    )
    return "\n".join(
        f"{'用户' if m.role == 'user' else '助理'}：{m.content[:500]}" for m in reversed(messages)
    )


def extract_conversation_memory(
    db: Session,
    conversation_id: UUID,
    *,
    llm_factory: Callable[[Session, Conversation, Run], BaseChatModel],
    now: datetime | None = None,
) -> dict[str, int]:
    """Extract memories from an ended conversation. Safe to run repeatedly: it replaces its own output."""
    current = now or datetime.now(UTC)
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.end_user_id is None or conversation.turns < 1:
        return {}
    from zhideck.portal_profile_service import memory_allowed_for_end_user

    if not memory_allowed_for_end_user(db, conversation.tenant_id, conversation.end_user_id):
        return {}  # the administrator or the employee switched personal memory off: nothing is written (T-145)
    tier = memory_tier(db, conversation.tenant_id)
    if tier == "short":
        logger.info("Long-term memory skipped: the tenant's plan has no long-term memory (tenant %s)", conversation.tenant_id)
        return {}  # long-term memory is not part of the tenant's plan
    run = db.scalar(
        select(Run).where(Run.conversation_id == conversation.id).order_by(Run.created_at.desc()).limit(1)
    )
    if run is None:
        return {}
    oc = OCConfig.model_validate((run.config or {}).get("oc") or {})
    long_term, short_term = oc.memory.long_term, oc.memory.short_term
    if not long_term.enabled:
        return {}
    transcript = _transcript(db, conversation)
    if not transcript.strip():
        return {}

    llm = llm_factory(db, conversation, run)
    parsed = _extract_with_retry(llm, run, conversation.id, transcript)

    written: dict[str, int] = {}
    if short_term.enabled and long_term.user_memory.enabled:
        entries = [
            (item.type, _clean(item.text))
            for item in parsed.user_memory
            if item.type in short_term.type_whitelist
        ]
        written["memory"] = _write_with_reconcile(
            db, conversation, "memory", entries, llm=llm,
            assistant_id=conversation.assistant_id, retention_days=long_term.user_memory.retention_days, now=current,
        )
    if long_term.user_profile.enabled and long_term.user_profile.write_enabled:
        entries = [(None, _clean(item.text)) for item in parsed.profile]
        written["profile"] = _write_with_reconcile(
            db, conversation, "profile", entries, llm=llm,
            # one profile for every assistant of the tenant only where the plan allows it; otherwise it belongs to this assistant
            assistant_id=None if tier == "all_cross_assistant" else conversation.assistant_id,
            retention_days=long_term.user_profile.retention_days, now=current,
        )
    if long_term.tools.enabled:
        written["tools"] = _write_tool_memory(db, conversation, assistant_id=conversation.assistant_id, retention_days=long_term.tools.retention_days, now=current)
    if long_term.session.enabled:
        summary = _clean(parsed.session_summary)
        written["session"] = _replace_entries(
            db, conversation, "session", [(None, summary)] if summary else [],
            assistant_id=conversation.assistant_id, retention_days=long_term.session.retention_days, now=current,
        )
    db.commit()
    return written


def _write_tool_memory(db: Session, conversation: Conversation, *, assistant_id: UUID, retention_days: int, now: datetime) -> int:
    """The Tools file (OC-021): which tools the user's conversations called, counted from the call records (metadata only — no arguments
    or results). One entry per tool, refreshed when the tool is used again."""
    from zhideck.models.tools import ToolInvocation
    from zhideck.tools import policy as tool_policy

    run_ids = [r for r in db.scalars(select(Run.id).where(Run.conversation_id == conversation.id))]
    if not run_ids:
        return 0
    rows = db.execute(
        select(ToolInvocation.tool_name, func.count()).where(ToolInvocation.run_id.in_(run_ids), ToolInvocation.status == "ok")
        .group_by(ToolInvocation.tool_name).order_by(func.count().desc()).limit(MAX_TOOL_ENTRIES)
    ).all()
    written = 0
    for name, count in rows:
        entry = tool_policy.entry_for_tool(db, conversation.tenant_id, name)
        label = _clean(entry.name if entry is not None else name)[:80]
        text = f"用过工具“{label}”（最近一次会话调用 {count} 次）"
        existing = db.scalar(
            select(EndUserMemory).where(
                EndUserMemory.tenant_id == conversation.tenant_id, EndUserMemory.end_user_id == conversation.end_user_id,
                EndUserMemory.assistant_id == assistant_id, EndUserMemory.file == "tools", EndUserMemory.content.startswith(f"用过工具“{label}”", autoescape=True),
            )
        )
        if existing is not None:
            existing.content, existing.expires_at, existing.source_conversation_id = text, now + timedelta(days=retention_days), conversation.id
        else:
            written += _append_entry(db, conversation, "tools", None, text, assistant_id=assistant_id, retention_days=retention_days, now=now)
    return written


# ---------------------------------------------------------------------------
# Deletion and retention.
# ---------------------------------------------------------------------------


def delete_end_user_memories(db: Session, tenant_id: UUID, end_user_id: UUID, *, actor_user_id: UUID | None = None) -> int:
    """Delete every memory of one end user (right to erasure, PIPL / GDPR). Returns the number removed."""
    result = db.execute(
        delete(EndUserMemory).where(EndUserMemory.tenant_id == tenant_id, EndUserMemory.end_user_id == end_user_id)
    )
    removed = result.rowcount or 0
    db.add(
        AuditEvent(
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action="memory.user_deleted",
            details={"end_user_id": str(end_user_id), "entries": str(removed)},
        )
    )
    db.commit()
    return removed


def purge_expired_memories(db: Session, now: datetime | None = None) -> int:
    current = now or datetime.now(UTC)
    result = db.execute(
        delete(EndUserMemory).where(EndUserMemory.expires_at.is_not(None), EndUserMemory.expires_at <= current)
    )
    removed = result.rowcount or 0
    if removed:
        db.add(AuditEvent(action="memory.retention_purged", details={"entries": str(removed)}))
    db.commit()
    return removed

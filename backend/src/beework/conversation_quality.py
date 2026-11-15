"""Conversation quality score (T-080, OPS-005, PRD 8.3#18 — provisional, to be calibrated).

When a conversation ends, a model judges it on three things — did the assistant understand the question, is the answer grounded, was the
problem resolved — each 0–100. The score is their weighted average (equal weights for now). The judging prompt and the weights are
configuration (``QUALITY_PROMPT``, ``QUALITY_WEIGHTS``) so they can be replaced without code, and the judge itself is injected, so a test or a
different model can stand in. A conversation is judged once: a stored score is never replaced by a repeat of the job. The judging call goes
through the tenant's gateway key like any other, so its points are counted; it is tagged ``eval_auto``.
"""

import json
import logging
import re
from collections.abc import Callable
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from beework import conversations
from beework.config import settings
from beework.models.conversations import Conversation, Message
from beework.models.runtime import Run
from beework.runtime.dsl import AssistantDSLv1
from beework.worker.queue import enqueue, job_handler

logger = logging.getLogger(__name__)

DIMENSIONS = ("understanding", "grounded", "resolved")
LABELS = {"understanding": "理解准确", "grounded": "回答有据", "resolved": "是否解决"}
# Real conversations of end users are judged; test, debug and employee-portal conversations are not (they cost points and mean nothing here).
UNSCORED_SOURCES = ("debug", "test", "eval", "portal")
MAX_TRANSCRIPT_CHARS = 6000

DEFAULT_PROMPT = (
    "你是客服质量评审员。下面是一段用户与智能体的对话（含智能体引用的知识来源）。请从三个方面各打 0–100 分：\n"
    "- understanding：智能体是否准确理解了用户的问题；\n"
    "- grounded：回答是否有依据（引用了知识来源或工具结果，没有编造）；\n"
    "- resolved：用户的问题最终是否得到解决。\n"
    '只输出 JSON，如 {"understanding": 85, "grounded": 70, "resolved": 90}，不要输出其他内容。'
)


def prompt() -> str:
    return settings.quality_prompt.strip() or DEFAULT_PROMPT


def weights() -> dict[str, float]:
    """``QUALITY_WEIGHTS`` as three numbers in the order of ``DIMENSIONS`` ("1,1,1"); anything unusable falls back to equal weights."""
    try:
        values = [float(v) for v in settings.quality_weights.split(",")]
        if len(values) == len(DIMENSIONS) and all(v >= 0 for v in values) and sum(values) > 0:
            return dict(zip(DIMENSIONS, values, strict=True))
    except ValueError:
        pass
    return dict.fromkeys(DIMENSIONS, 1.0)


def combine(scores: dict[str, int]) -> int:
    weight = weights()
    return round(sum(scores[d] * weight[d] for d in DIMENSIONS) / sum(weight.values()))


def parse(text: str) -> dict[str, int]:
    """The three scores from the judge's answer (it may wrap the JSON in prose or a code fence). Raises ``ValueError`` when they are not all there."""
    found = re.search(r"\{.*\}", text, re.S)
    if found is None:
        raise ValueError("评分结果里没有 JSON")
    data = json.loads(found.group(0))
    scores = {}
    for dimension in DIMENSIONS:
        value = data.get(dimension)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"评分结果缺少 {dimension}")
        scores[dimension] = max(0, min(100, round(value)))
    return scores


def transcript(db: Session, conversation: Conversation) -> str:
    rows = list(db.scalars(
        select(Message).where(Message.conversation_id == conversation.id, Message.role.in_(("user", "assistant", "human_agent"))).order_by(Message.seq.desc()).limit(40)
    ))
    lines = []
    for message in reversed(rows):
        who = "用户" if message.role == "user" else "智能体"
        lines.append(f"{who}：{message.content[:500]}")
        if message.role == "assistant" and message.citations:
            sources = "、".join(sorted({str(c.get("document") or c.get("document_name") or "") for c in message.citations} - {""}))
            lines.append(f"（引用来源：{sources or '有'}）")
    return "\n".join(lines)[-MAX_TRANSCRIPT_CHARS:]


def score_conversation(db: Session, conversation_id: UUID, *, llm_factory: Callable[[Session, Conversation, Run], BaseChatModel]) -> dict[str, int] | None:
    """Judge one ended conversation and store the result. Returns the three scores, or ``None`` when there was nothing to judge or it was judged before."""
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.quality_score is not None or conversation.source in UNSCORED_SOURCES or conversation.turns < 1:
        return None
    text = transcript(db, conversation)
    run = db.scalar(select(Run).where(Run.conversation_id == conversation.id).order_by(Run.created_at.desc()).limit(1))
    if not text.strip() or run is None:
        return None
    answer = llm_factory(db, conversation, run).invoke([("system", prompt()), ("human", text)])
    scores = parse(answer.content if isinstance(answer.content, str) else "")
    conversation.quality_score = combine(scores)
    conversation.quality_detail = scores
    db.commit()
    return scores


def enqueue_scoring(db: Session, conversation: Conversation) -> None:
    """Conversation-ended hook: queue the judging in the caller's transaction (one job per conversation, however often it ends and reopens)."""
    if conversation.source in UNSCORED_SOURCES or conversation.turns < 1 or conversation.quality_score is not None:
        return
    enqueue(db, "conversations.score", {"conversation_id": str(conversation.id)}, tenant_id=conversation.tenant_id, idempotency_key=f"conversations.score:{conversation.id}")


if enqueue_scoring not in conversations.CONVERSATION_ENDED_HOOKS:
    conversations.CONVERSATION_ENDED_HOOKS.append(enqueue_scoring)


def gateway_judge(db: Session, conversation: Conversation, run: Run) -> BaseChatModel:
    """The judge: the conversation's own model through the tenant's gateway key, tagged ``eval_auto`` so its points are accounted as evaluation."""
    from beework.runtime.executor import (
        gateway_llm_for,  # late: the executor pulls in the API layer, which must not load while the worker imports its jobs
    )

    dsl = AssistantDSLv1.model_validate(run.config)
    return gateway_llm_for(
        db, run.tenant_id, run.environment, dsl,
        {"tenant_id": str(run.tenant_id), "assistant_id": str(run.assistant_id), "source": "eval_auto", "conversation_id": str(conversation.id)},
    )


@job_handler("conversations.score")
def score_job(db: Session, payload: dict) -> None:
    # A failure (gateway down, an answer that is not JSON) raises and is retried with backoff; a stored score ends the retries.
    score_conversation(db, UUID(payload["conversation_id"]), llm_factory=gateway_judge)

"""AI-generated suggested questions for an agent (the “推荐问题” of the basics page).

Same shape as the prompt suggestion: the call goes through the environment's default chat model, is billed as ``source=debug`` and nothing is
saved here; the editor puts the questions into the form and saves them with the agent.
"""

import json
import re
from pathlib import Path

from fastapi import APIRouter, Depends
from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy.orm import Session

from zhideck.api.assistants import _can_edit, _load
from zhideck.api.conventions import ApiError, current_environment
from zhideck.api.prompt_suggestions import run_suggestion_model
from zhideck.auth import require_csrf
from zhideck.db import get_db
from zhideck.models import AUDIT_ACTION_DESCRIPTIONS, AuditEvent, Membership
from zhideck.rbac import require_tenant_permission
from zhideck.schemas.assistants import QuestionSuggestionRequest, QuestionSuggestionResponse

router = APIRouter()

TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "prompts"
MAX_QUESTIONS = 4
MAX_LENGTH = 60

AUDIT_ACTION_DESCRIPTIONS.setdefault("assistant.question_suggestion", "使用 AI 生成推荐问题")


def load_system_prompt(locale: str) -> str:
    return (TEMPLATE_DIR / f"question_suggestion.{locale}.md").read_text(encoding="utf-8").strip()


def build_user_message(payload: QuestionSuggestionRequest) -> str:
    zh = payload.locale != "en"
    lines = [
        f"{'智能体名称' if zh else 'Agent name'}：{payload.name.strip()}",
        f"{'简介' if zh else 'Description'}：{payload.description.strip() or ('（无）' if zh else '(none)')}",
        f"{'提示词（仅供参考）' if zh else 'Prompt (for reference only)'}：\n{payload.prompt.strip()[:3000] or ('（无）' if zh else '(none)')}",
    ]
    if payload.existing:
        lines.append(("已有的推荐问题：\n" if zh else "Existing suggested questions:\n") + "\n".join(f"- {item}" for item in payload.existing))
    return "\n\n".join(lines)


def parse_questions(text: str) -> list[str]:
    """The questions in a model reply: a JSON array when it behaves, otherwise one per line. Trimmed, unique, short enough, at most four."""
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()
    items: list[str]
    try:
        data = json.loads(stripped)
        items = [str(item) for item in data] if isinstance(data, list) else []
    except ValueError:
        items = [re.sub(r"^\s*(?:[-*•]|\d+[.、)])\s*", "", line) for line in stripped.splitlines()]
    cleaned: list[str] = []
    for item in items:
        text_item = " ".join(item.strip().strip('"').split())
        if text_item and len(text_item) <= MAX_LENGTH and text_item not in cleaned:
            cleaned.append(text_item)
    return cleaned[:MAX_QUESTIONS]


@router.post("/assistants/question-suggestions", response_model=QuestionSuggestionResponse)
def create_question_suggestions(
    payload: QuestionSuggestionRequest,
    membership: Membership = Depends(require_tenant_permission("assistants:edit")),
    _: None = Depends(require_csrf),
    environment: str = Depends(current_environment),
    db: Session = Depends(get_db),
) -> QuestionSuggestionResponse:
    """Generate (never save) up to four suggested questions. An ``assistant_id`` ties the call to an editable agent."""
    if payload.assistant_id is not None:
        assistant = _load(db, membership, payload.assistant_id)
        if not _can_edit(membership, assistant, db):
            raise ApiError(403, "auth.forbidden", "当前角色无权修改此智能体")
    messages = [SystemMessage(content=load_system_prompt(payload.locale)), HumanMessage(content=build_user_message(payload))]
    content, model_id = run_suggestion_model(db, membership, environment, assistant_id=payload.assistant_id, purpose="question_suggestion", messages=messages)
    questions = parse_questions(content)
    if not questions:
        raise ApiError(502, "question_suggestion.failed", "模型没有返回可用的推荐问题，请稍后重试")
    details = {"model_id": str(model_id), "locale": payload.locale, "count": str(len(questions))}
    if payload.assistant_id is not None:
        details["assistant_id"] = str(payload.assistant_id)
    db.add(AuditEvent(tenant_id=membership.tenant_id, actor_user_id=membership.user_id, action="assistant.question_suggestion", details=details))
    db.commit()
    return QuestionSuggestionResponse(questions=questions, locale=payload.locale, environment=environment, model_id=model_id)

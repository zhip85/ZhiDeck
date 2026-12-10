"""Human approval of an agent's tool call (T-181, HITL).

A registry entry can require approval (``approval_mode``: ``always`` or only for ``writes``). When an agent run calls such a
tool, the call is **not** executed: an approval request is opened (event ``tool_call``) carrying the redacted arguments, and
the model is told the action awaits approval so it can say so to the user. The run does not wait. When the approval is
granted the ``tool.call`` action runs the call once — the approval id is its idempotency key, and the approval counts as the
confirmation a write needs. A rejected, expired or withdrawn request never runs.
"""

import json
import logging
import time
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from zhideck.approvals import (
    ApplyContext,
    approval_action,
    approval_terminal_handler,
    ensure_policies,
    submit_change,
)
from zhideck.errors import ApiError
from zhideck.models.assistants import Assistant
from zhideck.pii import redact_data, redact_for_tenant

if TYPE_CHECKING:
    from zhideck.tools.executor import ToolContext, ToolResult, ToolSpec

log = logging.getLogger(__name__)

EVENT = "tool_call"
ACTION = "tool.call"
OBJECT_TYPE = "tool_call"
MAX_ARGUMENT_CHARS = 2000


def required(db: Session, ctx: "ToolContext", spec: "ToolSpec", name: str) -> bool:
    from zhideck.tools import policy as policy_mod

    entry = policy_mod.entry_for_tool(db, ctx.tenant_id, name)
    if entry is None or entry.approval_mode == "none":
        return False
    if not ensure_policies(db, ctx.tenant_id)[EVENT].enabled:
        return False  # the tenant switched approvals for tool calls off: the call goes the ordinary way (a write still asks the user)
    return entry.approval_mode == "always" or (entry.approval_mode == "writes" and spec.writes)


def request_approval(
    db: Session, ctx: "ToolContext", spec: "ToolSpec", name: str, args: dict[str, Any], index: int, started: float,
) -> "ToolResult":
    from zhideck.tools.executor import ToolResult, _record

    assistant = db.get(Assistant, ctx.assistant_id) if ctx.assistant_id else None
    agent = assistant.name if assistant else "智能体"
    redactor = lambda text: redact_for_tenant(db, ctx.tenant_id, text)  # noqa: E731
    shown = redact_data(args, redactor)
    rendered = json.dumps(shown, ensure_ascii=False, default=str)[:MAX_ARGUMENT_CHARS]
    try:
        with db.begin_nested():
            result = _submit(db, ctx, spec, name, args, agent, rendered)
    except ApiError as exc:  # e.g. nobody could approve: the call is refused and the run goes on
        _record(db, ctx, name, spec.source, spec, "denied", call_index=index, started=started, code="tool.approval_unavailable")
        return ToolResult(status="error", code="tool.approval_unavailable", call_index=index, content=f"该操作需要人工审批，但无法提交审批单（{exc.detail}），未执行。")
    db.commit()
    if result.applied_directly:  # the policy is off: the action has already run it
        return ToolResult(status="ok", content="该操作已执行（审批策略已关闭）", call_index=index)
    _record(db, ctx, name, spec.source, spec, "denied", call_index=index, started=started, code="tool.approval_pending")
    return ToolResult(
        status="error", code="tool.approval_pending", call_index=index,
        content="该操作需要人工审批，已提交审批单，尚未执行；通过后会自动执行。请告知用户已提交审批，不要声称已完成。",
    )


def _resolve_conversation_id(db: Session, ctx: "ToolContext") -> UUID | None:
    if ctx.conversation_id is not None:
        return ctx.conversation_id
    if ctx.run_id is not None:
        from zhideck.models.runtime import Run

        run = db.get(Run, ctx.run_id)
        if run is not None and run.conversation_id is not None:
            return run.conversation_id
    return None


def _submit(db: Session, ctx: "ToolContext", spec: "ToolSpec", name: str, args: dict[str, Any], agent: str, rendered: str):
    tool_title = spec.description.splitlines()[0][:60] if spec.description else name
    conv_id = _resolve_conversation_id(db, ctx)
    return submit_change(
        db,
        tenant_id=ctx.tenant_id,
        event=EVENT,
        action=ACTION,
        object_type=OBJECT_TYPE,
        object_id=uuid4(),
        title=f"{agent} · {tool_title}",
        description=f"{agent} 请求调用工具，等待人工审批后才会执行。",
        payload={
            "tool": name,
            "tool_title": tool_title,
            "arguments": args,
            "assistant_id": str(ctx.assistant_id) if ctx.assistant_id else None,
            "agent_name": agent,
            "run_id": str(ctx.run_id) if ctx.run_id else None,
            "conversation_id": str(conv_id) if conv_id else None,
            "end_user": ctx.end_user,
            "environment": ctx.environment,
        },
        change_diff=[{"section": "tool_call", "field": name, "from": None, "to": rendered}],
        checks=[{"label": "写操作" if spec.writes else "只读工具", "level": "warn" if spec.writes else "ok"}],
        requester_id=None,
    )


def append_hitl_feedback(
    db: Session,
    *,
    tenant_id: UUID,
    conversation_id: UUID,
    run_id: UUID | None,
    status: str,
    agent: str,
    tool_title: str,
    content: str = "",
    reason: str | None = None,
) -> None:
    from zhideck.conversations import append_message
    from zhideck.models.conversations import Conversation
    from zhideck.pii import redact_for_tenant

    conversation = db.get(Conversation, conversation_id, with_for_update=True)
    if conversation is None or conversation.tenant_id != tenant_id:
        return

    if status == "ok":
        redacted = redact_for_tenant(db, tenant_id, content) if content else "（无返回内容）"
        msg = (
            f"【操作已执行】{agent} 申请调用的工具「{tool_title}」已获管理员审批通过并成功执行。\n\n"
            f"执行结果：\n{redacted}"
        )
    elif status == "rejected":
        reason_text = f"\n\n审批意见：{reason}" if reason else ""
        msg = f"【操作未获批准】{agent} 申请调用的工具「{tool_title}」已被管理员驳回，操作未执行。{reason_text}"
    elif status in ("withdrawn", "expired"):
        label = "撤回" if status == "withdrawn" else "超时失效"
        msg = f"【操作已取消】{agent} 申请调用的工具「{tool_title}」审批单已{label}，操作未执行。"
    else:  # error
        redacted = redact_for_tenant(db, tenant_id, content) if content else "未知错误"
        msg = (
            f"【操作执行失败】{agent} 申请调用的工具「{tool_title}」已获管理员审批通过，但在执行时发生错误：\n"
            f"{redacted}"
        )

    append_message(
        db,
        conversation,
        role="assistant",
        content=msg,
        run_id=run_id,
        generator="hitl_approval",
    )


@approval_action(ACTION)
def run_approved_call(db: Session, context: ApplyContext) -> None:
    from zhideck.runtime.errors import RunTimedOut
    from zhideck.tools.executor import ToolContext, ToolResult, _record, invoke_tool

    payload = context.payload
    name = str(payload["tool"])
    conv_id_str = payload.get("conversation_id")
    conv_id = UUID(conv_id_str) if conv_id_str else None
    run_id_str = payload.get("run_id")
    run_id = UUID(run_id_str) if run_id_str else None
    assistant_id_str = payload.get("assistant_id")
    assistant_id = UUID(assistant_id_str) if assistant_id_str else None
    agent = payload.get("agent_name") or "智能体"
    tool_title = payload.get("tool_title") or name

    ctx = ToolContext(
        tenant_id=context.tenant_id,
        allowed=frozenset({name}),
        assistant_id=assistant_id,
        run_id=run_id,
        conversation_id=conv_id,
        end_user=payload.get("end_user"),
        environment=payload.get("environment") or "production",
        approval_id=context.approval_id or context.object_id,
    )
    # The executor commits its records; a session of its own keeps that out of the approval's transaction and its row lock.
    with Session(bind=db.get_bind()) as side:
        started = time.monotonic()
        try:
            result = invoke_tool(side, ctx, name, payload.get("arguments") or {}, confirmed=True, call_index=1)
        except RunTimedOut as exc:
            _record(side, ctx, name, name.partition(":")[0], None, "error", call_index=1, started=started, code=exc.code)
            result = ToolResult(status="error", code=exc.code, content=exc.message, call_index=1)

    if conv_id is not None:
        try:
            with Session(bind=db.get_bind()) as side:
                append_hitl_feedback(
                    side,
                    tenant_id=context.tenant_id,
                    conversation_id=conv_id,
                    run_id=run_id,
                    status="ok" if result.status == "ok" else "error",
                    agent=agent,
                    tool_title=tool_title,
                    content=result.content,
                )
                side.commit()
        except Exception:  # noqa: BLE001 - the tool already ran; feedback delivery must not change its outcome
            log.exception("HITL feedback for approval %s could not be written", context.approval_id)

    if result.status == "error":
        raise RuntimeError(result.content or "工具执行失败")
    log.info("approved tool call %s ran (%s)", name, result.status)


@approval_terminal_handler(ACTION)
def handle_terminal_tool_approval(db: Session, request: Any, status: str, comment: str | None) -> None:
    payload = request.payload or {}
    conv_id_str = payload.get("conversation_id")
    if not conv_id_str:
        return
    conv_id = UUID(conv_id_str)
    run_id_str = payload.get("run_id")
    run_id = UUID(run_id_str) if run_id_str else None
    agent = payload.get("agent_name") or "智能体"
    tool_title = payload.get("tool_title") or payload.get("tool") or "未知工具"

    # Written in the approval's own transaction: a rollback of the decision also drops this message.
    # A savepoint keeps a failing write from aborting that transaction.
    with db.begin_nested():
        append_hitl_feedback(
            db,
            tenant_id=request.tenant_id,
            conversation_id=conv_id,
            run_id=run_id,
            status=status,
            agent=agent,
            tool_title=tool_title,
            content="",
            reason=comment,
        )

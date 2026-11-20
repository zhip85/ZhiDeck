"""Human approval of an agent's tool call (T-181, HITL).

A registry entry can require approval (``approval_mode``: ``always`` or only for ``writes``). When an agent run calls such a
tool, the call is **not** executed: an approval request is opened (event ``tool_call``) carrying the redacted arguments, and
the model is told the action awaits approval so it can say so to the user. The run does not wait. When the approval is
granted the ``tool.call`` action runs the call once — the approval id is its idempotency key, and the approval counts as the
confirmation a write needs. A rejected, expired or withdrawn request never runs.
"""

import json
import logging
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from beework.approvals import ApplyContext, approval_action, ensure_policies, submit_change
from beework.errors import ApiError
from beework.models.assistants import Assistant
from beework.pii import redact_data, redact_for_tenant

if TYPE_CHECKING:
    from beework.tools.executor import ToolContext, ToolResult, ToolSpec

log = logging.getLogger(__name__)

EVENT = "tool_call"
ACTION = "tool.call"
OBJECT_TYPE = "tool_call"
MAX_ARGUMENT_CHARS = 2000


def required(db: Session, ctx: "ToolContext", spec: "ToolSpec", name: str) -> bool:
    from beework.tools import policy as policy_mod

    entry = policy_mod.entry_for_tool(db, ctx.tenant_id, name)
    if entry is None or entry.approval_mode == "none":
        return False
    if not ensure_policies(db, ctx.tenant_id)[EVENT].enabled:
        return False  # the tenant switched approvals for tool calls off: the call goes the ordinary way (a write still asks the user)
    return entry.approval_mode == "always" or (entry.approval_mode == "writes" and spec.writes)


def request_approval(
    db: Session, ctx: "ToolContext", spec: "ToolSpec", name: str, args: dict[str, Any], index: int, started: float,
) -> "ToolResult":
    from beework.tools.executor import ToolResult, _record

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


def _submit(db: Session, ctx: "ToolContext", spec: "ToolSpec", name: str, args: dict[str, Any], agent: str, rendered: str):
    return submit_change(
        db,
        tenant_id=ctx.tenant_id,
        event=EVENT,
        action=ACTION,
        object_type=OBJECT_TYPE,
        object_id=uuid4(),
        title=f"{agent} · {spec.description.splitlines()[0][:60] if spec.description else name}",
        description=f"{agent} 请求调用工具，等待人工审批后才会执行。",
        payload={
            "tool": name, "arguments": args, "assistant_id": str(ctx.assistant_id) if ctx.assistant_id else None,
            "run_id": str(ctx.run_id) if ctx.run_id else None, "end_user": ctx.end_user, "environment": ctx.environment,
        },
        change_diff=[{"section": "tool_call", "field": name, "from": None, "to": rendered}],
        checks=[{"label": "写操作" if spec.writes else "只读工具", "level": "warn" if spec.writes else "ok"}],
        requester_id=None,
    )


@approval_action(ACTION)
def run_approved_call(db: Session, context: ApplyContext) -> None:
    from beework.tools.executor import ToolContext, invoke_tool

    payload = context.payload
    name = str(payload["tool"])
    ctx = ToolContext(
        tenant_id=context.tenant_id, allowed=frozenset({name}), assistant_id=UUID(payload["assistant_id"]) if payload.get("assistant_id") else None,
        end_user=payload.get("end_user"), environment=payload.get("environment") or "production",
        approval_id=context.approval_id or context.object_id,
    )
    # The executor commits its records; a session of its own keeps that out of the approval's transaction and its row lock.
    with Session(bind=db.get_bind()) as side:
        result = invoke_tool(side, ctx, name, payload.get("arguments") or {}, confirmed=True, call_index=1)
    if result.status == "error":
        raise RuntimeError(result.content or "工具执行失败")
    log.info("approved tool call %s ran (%s)", name, result.status)

"""End-user confirmation of a paused write (T-164)."""

import logging
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from zhideck.conversations import append_message
from zhideck.errors import ApiError
from zhideck.models import AuditEvent
from zhideck.models.conversations import Conversation
from zhideck.models.runtime import Run
from zhideck.runtime.checkpointer import delete_run_checkpoint
from zhideck.worker.events import publish_run_event
from zhideck.worker.queue import enqueue

AWAITING = "awaiting"
logger = logging.getLogger(__name__)


def confirm_run(db: Session, run: Run, *, approved: bool, confirmation_seq: int, actor_user_id=None) -> Run:
    """Resolve the pending confirmation of a locked run. Idempotent only in the sense that a second call is refused."""
    pending = run.pending_confirmation or {}
    if run.status != AWAITING or pending.get("status") != "pending":
        raise ApiError(409, "run.not_awaiting_confirmation", "该运行不需要确认")
    seq = int(pending.get("seq") or 0)
    if confirmation_seq != seq:
        raise ApiError(409, "conflict.stale", "待确认操作已变更，请刷新后重新确认")
    if not approved:
        run_id = run.id
        run.pending_confirmation = {"status": "rejected", "seq": seq}
        run.status = "cancelled"
        run.finished_at = datetime.now(UTC)
        if run.conversation_id is not None:
            conversation = db.get(Conversation, run.conversation_id, with_for_update=True)
            if conversation is not None and conversation.tenant_id == run.tenant_id:
                append_message(
                    db, conversation, "assistant", "操作已取消，未执行。", run_id=run.id, generator="confirmation",
                )
        db.add(AuditEvent(
            tenant_id=run.tenant_id, actor_user_id=actor_user_id, action="assistant.run_confirmation_rejected",
            details={"assistant_id": str(run.assistant_id), "run_id": str(run.id)},
        ))
        publish_run_event(db, run_id, "cancelled", {"reason": "confirmation_rejected"}, tenant_id=run.tenant_id)
        # The saver uses a separate connection. Keep its checkpoint until cancellation is durable.
        try:
            delete_run_checkpoint(str(run_id))
        except Exception:
            logger.exception("Could not delete checkpoint for cancelled run %s", run_id)
        return run

    seq += 1
    run.pending_confirmation = {**pending, "status": "confirmed", "seq": seq}
    run.status = "queued"
    run.cancel_requested = False
    db.add(AuditEvent(
        tenant_id=run.tenant_id, actor_user_id=actor_user_id, action="assistant.run_confirmed",
        details={"assistant_id": str(run.assistant_id), "run_id": str(run.id)},
    ))
    enqueue(
        db, "runtime.execute", {"run_id": str(run.id)}, tenant_id=run.tenant_id,
        idempotency_key=f"runtime.confirm:{run.id}:{seq}",
    )
    # Commits the run, its job and the audit row, then wakes the stream that stayed open on the confirmation event.
    publish_run_event(db, run.id, "confirmation_accepted", {}, tenant_id=run.tenant_id)
    return run

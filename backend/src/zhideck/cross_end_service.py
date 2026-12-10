'''Cross-end confirmations and task audit correlation (T-187/SV-02, PLAN 3.2 and 3.3).

* One confirmation_id has one server-side state. Only the first terminal decision is accepted (a conditional UPDATE decides the race);
  a later one gets 409 ``confirmation.already_decided`` and an audit event.
* An approved confirmation is the voucher of 3.3 step 4: it is bound to tenant, user, device, task_id, attempt and the digest of the
  normalised action, and it expires. ``verify_voucher`` is what the device-side check calls.
* Every event of one task_id is linked (correlation_id = task_id) so the server can return one merged task audit.
'''

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from zhideck.api.common import lock_tenant
from zhideck.errors import ApiError
from zhideck.models import AuditEvent, utc_now
from zhideck.models.cross_end import CrossEndConfirmation, TaskAuditLink
from zhideck.models.device_tasks import DeviceTask

PENDING, APPROVED, REJECTED, REVOKED, EXPIRED = 'pending', 'approved', 'rejected', 'revoked', 'expired'
ACTION_MAX_CHARS = 8000
NOT_FOUND_TASK = ('not_found', '未找到指定任务')
NOT_FOUND_CONFIRMATION = ('not_found', '未找到指定确认')


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _sha(value: object) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def action_digest(kind: str, params: dict[str, Any], target: str | None) -> str:
    '''The digest of the canonical action: kind, normalised parameters and target (PLAN 3.3 step 4).'''
    canonical = json.dumps({'kind': kind, 'params': params, 'target': target}, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    if len(canonical) > ACTION_MAX_CHARS:
        raise ApiError(422, 'confirmation.action_too_large', '动作参数过大')
    return hashlib.sha256(canonical.encode()).hexdigest()


def effective_status(confirmation: CrossEndConfirmation, now: datetime | None = None) -> str:
    '''What readers see: a pending or approved confirmation past its validity period is expired even before anything persists that.'''
    if confirmation.status in (PENDING, APPROVED) and _aware(confirmation.expires_at) <= (now or utc_now()):
        return EXPIRED
    return confirmation.status


# -- task ownership and audit correlation ------------------------------------------------------------------

def authoritative_task(db: Session, tenant_id: UUID, task_id: UUID) -> DeviceTask | None:
    '''The task record of SV-01 is the only authority on who owns a task and what it is (052 F02); no audit event creates ownership.'''
    return db.scalar(select(DeviceTask).where(DeviceTask.tenant_id == tenant_id, DeviceTask.id == task_id))


def task_owner(db: Session, tenant_id: UUID, task_id: UUID) -> UUID | None:
    task = authoritative_task(db, tenant_id, task_id)
    return task.user_id if task is not None else None


def ensure_task_owner(db: Session, tenant_id: UUID, task_id: UUID, user_id: UUID) -> DeviceTask:
    '''A task that does not exist, another employee's and another tenant's are the same plain 404.'''
    task = authoritative_task(db, tenant_id, task_id)
    if task is None or task.user_id != user_id:
        raise ApiError(404, *NOT_FOUND_TASK)
    return task


def _task_mismatches(
    task: DeviceTask, device_id: UUID, attempt: int, kind: str, params: dict[str, Any], target: str | None, confirm_level: str | None = None,
) -> list[str]:
    '''What a claimed binding gets wrong about the real task: device, attempt, action (SV-01 digest of device, kind, parameters) and level.'''
    from zhideck import device_task_service

    wrong: list[str] = []
    if task.device_id != device_id:
        wrong.append('device')
    if task.attempt != attempt:
        wrong.append('attempt')
    if target is not None or device_task_service.action_digest(device_id, kind, params) != task.action_digest:
        wrong.append('action')
    if confirm_level is not None and task.confirm_level != confirm_level:
        wrong.append('confirm_level')
    return wrong


def _task_open(task: DeviceTask) -> bool:
    from zhideck import device_task_service

    return task.status in device_task_service.ACTIVE


def record_task_audit(
    db: Session, *, tenant_id: UUID, task_id: UUID, owner_user_id: UUID, actor_user_id: UUID | None, source: str, stage: str,
    attempt: int | None = None, confirmation_id: UUID | None = None, event_key: str | None = None, payload_hash: str | None = None,
    extra: dict[str, Any] | None = None, result: str = 'success', link: bool = True,
) -> AuditEvent:
    '''Add one audit event carrying task_id and correlation_id and, with ``link``, its task link. The caller commits.'''
    correlation_id = str(task_id)
    details: dict[str, str] = {'task_id': str(task_id), 'correlation_id': correlation_id, 'source': source, 'stage': stage}
    if attempt is not None:
        details['attempt'] = str(attempt)
    if confirmation_id is not None:
        details['confirmation_id'] = str(confirmation_id)
    for key, value in (extra or {}).items():
        details.setdefault(str(key), str(value)[:500])
    audit = AuditEvent(id=uuid4(), tenant_id=tenant_id, actor_user_id=actor_user_id, action=f'cross_end.{stage}', result=result, details=details)
    db.add(audit)
    if link:
        db.flush()
        db.add(TaskAuditLink(
            tenant_id=tenant_id, task_id=task_id, owner_user_id=owner_user_id, audit_event_id=audit.id, correlation_id=correlation_id,
            source=source, stage=stage, attempt=attempt, confirmation_id=confirmation_id, event_key=event_key, payload_hash=payload_hash,
        ))
    return audit


def _entry_of(db: Session, link: TaskAuditLink, seq: int = 0) -> dict[str, Any]:
    audit = db.get(AuditEvent, link.audit_event_id)
    return {
        'seq': seq, 'action': audit.action, 'stage': link.stage, 'source': link.source, 'attempt': link.attempt,
        'confirmation_id': link.confirmation_id, 'actor_user_id': audit.actor_user_id, 'result': audit.result,
        'details': {str(k): str(v) for k, v in (audit.details or {}).items()}, 'created_at': audit.created_at,
    }


def _link_by_key(db: Session, tenant_id: UUID, task_id: UUID, source: str, event_key: str) -> TaskAuditLink | None:
    return db.scalar(select(TaskAuditLink).where(
        TaskAuditLink.tenant_id == tenant_id, TaskAuditLink.task_id == task_id,
        TaskAuditLink.source == source, TaskAuditLink.event_key == event_key,
    ))


def _same_report_or_conflict(
    db: Session, existing: TaskAuditLink, payload_hash: str, *, user_id: UUID, task_id: UUID,
) -> tuple[dict[str, Any], bool]:
    if existing.payload_hash == payload_hash:
        return _entry_of(db, existing), True
    record_task_audit(
        db, tenant_id=existing.tenant_id, task_id=task_id, owner_user_id=user_id, actor_user_id=user_id, source=existing.source,
        stage='event_rejected', result='failure', link=False, extra={'reason': 'same_key_different_payload', 'event_key': existing.event_key},
    )
    db.commit()
    raise ApiError(409, 'audit.event_conflict', '同一事件键已用于不同内容的审计回传')


def ingest_client_event(
    db: Session, *, tenant_id: UUID, user_id: UUID, task_id: UUID, stage: str, source: str, event_key: str,
    attempt: int | None, confirmation_id: UUID | None, details: dict[str, str],
) -> tuple[dict[str, Any], bool]:
    '''Record an event a client observed (WB-09 / WP-05) under the task. Idempotent on (task, source, event_key).'''
    ensure_task_owner(db, tenant_id, task_id, user_id)
    if confirmation_id is not None:
        confirmation = _own_confirmation(db, tenant_id, user_id, confirmation_id)
        if confirmation.task_id != task_id:
            raise ApiError(422, 'audit.confirmation_mismatch', '确认不属于该任务')
    payload_hash = _sha({'stage': stage, 'source': source, 'attempt': attempt, 'confirmation_id': confirmation_id, 'details': details})
    existing = _link_by_key(db, tenant_id, task_id, source, event_key)
    if existing is not None:
        return _same_report_or_conflict(db, existing, payload_hash, user_id=user_id, task_id=task_id)
    try:
        with db.begin_nested():
            record_task_audit(
                db, tenant_id=tenant_id, task_id=task_id, owner_user_id=user_id, actor_user_id=user_id, source=source, stage=stage,
                attempt=attempt, confirmation_id=confirmation_id, event_key=event_key, payload_hash=payload_hash, extra=details,
            )
    except IntegrityError:
        existing = _link_by_key(db, tenant_id, task_id, source, event_key)
        if existing is None:
            raise
        return _same_report_or_conflict(db, existing, payload_hash, user_id=user_id, task_id=task_id)
    db.commit()
    link = _link_by_key(db, tenant_id, task_id, source, event_key)
    return _entry_of(db, link), False


def task_audit(db: Session, tenant_id: UUID, user_id: UUID, task_id: UUID) -> list[dict[str, Any]]:
    '''The merged audit of one task: every linked event in tenant audit-chain order. Only the task's owner may read it.'''
    owner = task_owner(db, tenant_id, task_id)
    if owner is None or owner != user_id:
        raise ApiError(404, *NOT_FOUND_TASK)
    rows = db.execute(
        select(TaskAuditLink, AuditEvent)
        .join(AuditEvent, AuditEvent.id == TaskAuditLink.audit_event_id)
        .where(TaskAuditLink.tenant_id == tenant_id, TaskAuditLink.task_id == task_id)
        .order_by(AuditEvent.chain_sequence, AuditEvent.id)
    ).all()
    if not rows:
        raise ApiError(404, *NOT_FOUND_TASK)
    return [
        {
            'seq': index, 'action': audit.action, 'stage': link.stage, 'source': link.source, 'attempt': link.attempt,
            'confirmation_id': link.confirmation_id, 'actor_user_id': audit.actor_user_id, 'result': audit.result,
            'details': {str(k): str(v) for k, v in (audit.details or {}).items()}, 'created_at': audit.created_at,
        }
        for index, (link, audit) in enumerate(rows, start=1)
    ]


# -- confirmations ------------------------------------------------------------------------------------------

def _own_confirmation(db: Session, tenant_id: UUID, user_id: UUID, confirmation_id: UUID) -> CrossEndConfirmation:
    '''Another employee's and another tenant's confirmation are both a plain 404.'''
    confirmation = db.scalar(select(CrossEndConfirmation).where(
        CrossEndConfirmation.id == confirmation_id, CrossEndConfirmation.tenant_id == tenant_id, CrossEndConfirmation.user_id == user_id,
    ))
    if confirmation is None:
        raise ApiError(404, *NOT_FOUND_CONFIRMATION)
    return confirmation


def get_confirmation(db: Session, tenant_id: UUID, user_id: UUID, confirmation_id: UUID) -> CrossEndConfirmation:
    return _own_confirmation(db, tenant_id, user_id, confirmation_id)


def _by_attempt(db: Session, tenant_id: UUID, task_id: UUID, attempt: int) -> CrossEndConfirmation | None:
    return db.scalar(select(CrossEndConfirmation).where(
        CrossEndConfirmation.tenant_id == tenant_id, CrossEndConfirmation.task_id == task_id, CrossEndConfirmation.attempt == attempt,
    ))


def _refuse(
    db: Session, confirmation: CrossEndConfirmation, *, user_id: UUID, task_id: UUID, attempt: int | None, stage: str, reason: str,
    status_code: int, code: str, detail: str, link: bool = True, extra: dict[str, Any] | None = None,
) -> None:
    '''Leave an audit event for a refused request, commit it and answer with the error.'''
    record_task_audit(
        db, tenant_id=confirmation.tenant_id, task_id=task_id, owner_user_id=confirmation.user_id, actor_user_id=user_id, source='server',
        stage=stage, attempt=attempt, confirmation_id=confirmation.id, result='failure', link=link,
        extra={'reason': reason, 'current_status': confirmation.status, **(extra or {})},
    )
    db.commit()
    raise ApiError(status_code, code, detail)


def _refuse_request(db: Session, task: DeviceTask, *, user_id: UUID, attempt: int, reason: str, code: str, detail: str) -> None:
    '''A confirmation request the real task does not support: audit it under the task, commit that and answer 409.'''
    record_task_audit(
        db, tenant_id=task.tenant_id, task_id=task.id, owner_user_id=task.user_id, actor_user_id=user_id, source='server',
        stage='confirmation_request_rejected', attempt=attempt, result='failure', extra={'reason': reason, 'task_status': task.status},
    )
    db.commit()
    raise ApiError(409, code, detail)


def _same_request_or_conflict(
    db: Session, existing: CrossEndConfirmation, *, user_id: UUID, device_id: UUID, digest: str,
) -> tuple[CrossEndConfirmation, bool]:
    if existing.user_id != user_id:
        raise ApiError(404, *NOT_FOUND_TASK)
    if existing.device_id == device_id and existing.action_digest == digest:
        return existing, False
    _refuse(
        db, existing, user_id=user_id, task_id=existing.task_id, attempt=existing.attempt, stage='confirmation_request_rejected',
        reason='binding_conflict', status_code=409, code='confirmation.binding_conflict', detail='该任务的这一次尝试已有绑定不同设备或动作的确认',
    )
    raise AssertionError('unreachable')


def create_confirmation(
    db: Session, *, tenant_id: UUID, user_id: UUID, device_id: UUID, task_id: UUID, attempt: int, session_id: UUID | None,
    kind: str, params: dict[str, Any], target: str | None, summary: str, confirm_level: str, ttl_seconds: int, source: str,
) -> tuple[CrossEndConfirmation, bool]:
    '''Create the confirmation of one (task, attempt) or return the one that exists for the same device and action.'''
    lock_tenant(db, tenant_id)
    digest = action_digest(kind, params, target)
    task = ensure_task_owner(db, tenant_id, task_id, user_id)
    wrong = _task_mismatches(task, device_id, attempt, kind, params, target, confirm_level)
    if wrong:
        _refuse_request(
            db, task, user_id=user_id, attempt=attempt, reason='task_mismatch:' + ','.join(wrong), code='confirmation.task_mismatch',
            detail='确认请求与该任务的设备、尝试、动作或确认等级不符',
        )
    existing = _by_attempt(db, tenant_id, task_id, attempt)
    if existing is not None:
        return _same_request_or_conflict(db, existing, user_id=user_id, device_id=device_id, digest=digest)
    if not _task_open(task):
        _refuse_request(db, task, user_id=user_id, attempt=attempt, reason='task_closed', code='confirmation.task_closed', detail='任务已结束，不能再申请确认')
    now = utc_now()
    confirmation = CrossEndConfirmation(
        id=uuid4(), tenant_id=tenant_id, user_id=user_id, device_id=device_id, task_id=task_id, attempt=attempt, session_id=session_id,
        action_kind=kind, action_digest=digest, summary=summary, confirm_level=confirm_level, status=PENDING,
        expires_at=now + timedelta(seconds=ttl_seconds),
    )
    try:
        with db.begin_nested():
            db.add(confirmation)
            db.flush()
    except IntegrityError:
        existing = _by_attempt(db, tenant_id, task_id, attempt)
        if existing is None:
            raise
        return _same_request_or_conflict(db, existing, user_id=user_id, device_id=device_id, digest=digest)
    record_task_audit(
        db, tenant_id=tenant_id, task_id=task_id, owner_user_id=user_id, actor_user_id=user_id, source=source,
        stage='confirmation_requested', attempt=attempt, confirmation_id=confirmation.id,
        extra={'device_id': str(device_id), 'action_kind': kind, 'action_digest': digest, 'confirm_level': confirm_level},
    )
    db.commit()
    return confirmation, True


def _mark_expired(db: Session, confirmation: CrossEndConfirmation, user_id: UUID | None) -> bool:
    now = utc_now()
    result = db.execute(
        update(CrossEndConfirmation)
        .where(CrossEndConfirmation.id == confirmation.id, CrossEndConfirmation.status.in_((PENDING, APPROVED)), CrossEndConfirmation.expires_at <= now)
        .values(status=EXPIRED, updated_at=now).execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        return False
    db.refresh(confirmation)
    record_task_audit(
        db, tenant_id=confirmation.tenant_id, task_id=confirmation.task_id, owner_user_id=confirmation.user_id, actor_user_id=user_id,
        source='server', stage='confirmation_expired', attempt=confirmation.attempt, confirmation_id=confirmation.id,
    )
    return True


def decide(
    db: Session, *, tenant_id: UUID, user_id: UUID, confirmation_id: UUID, approve: bool, source: str,
) -> CrossEndConfirmation:
    '''Take the terminal decision on a confirmation. The first one wins; a later one is a 409 with an audit event.'''
    confirmation = _own_confirmation(db, tenant_id, user_id, confirmation_id)
    now = utc_now()
    new_status = APPROVED if approve else REJECTED
    result = db.execute(
        update(CrossEndConfirmation)
        .where(
            CrossEndConfirmation.id == confirmation.id, CrossEndConfirmation.tenant_id == tenant_id,
            CrossEndConfirmation.status == PENDING, CrossEndConfirmation.expires_at > now,
        )
        .values(status=new_status, decided_by=user_id, decided_source=source, decided_at=now, updated_at=now)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount == 1:
        db.refresh(confirmation)
        record_task_audit(
            db, tenant_id=tenant_id, task_id=confirmation.task_id, owner_user_id=confirmation.user_id, actor_user_id=user_id, source=source,
            stage='confirmation_approved' if approve else 'confirmation_rejected', attempt=confirmation.attempt,
            confirmation_id=confirmation.id, extra={'device_id': str(confirmation.device_id)},
        )
        db.commit()
        return confirmation
    db.refresh(confirmation)
    extra = {'attempted': 'approve' if approve else 'reject', 'decision_source': source}
    refusal = dict(
        user_id=user_id, task_id=confirmation.task_id, attempt=confirmation.attempt, stage='confirmation_decision_rejected', extra=extra,
    )
    if confirmation.status == PENDING and _mark_expired(db, confirmation, user_id):
        _refuse(db, confirmation, reason='expired', status_code=409, code='confirmation.expired', detail='确认已过期', **refusal)
    if confirmation.status == REVOKED:
        _refuse(db, confirmation, reason='revoked', status_code=409, code='confirmation.revoked', detail='确认已因撤权被撤销', **refusal)
    if confirmation.status == EXPIRED:
        _refuse(db, confirmation, reason='expired', status_code=409, code='confirmation.expired', detail='确认已过期', **refusal)
    _refuse(
        db, confirmation, reason='already_decided', status_code=409, code='confirmation.already_decided',
        detail=f'该确认已被决策（{confirmation.status}）', **refusal,
    )
    raise AssertionError('unreachable')


def verify_voucher(
    db: Session, *, tenant_id: UUID, user_id: UUID, confirmation_id: UUID, device_id: UUID, task_id: UUID, attempt: int,
    kind: str, params: dict[str, Any], target: str | None,
) -> CrossEndConfirmation:
    '''The check of PLAN 3.3 step 4: an approved, unexpired confirmation bound to exactly this tenant, user, device, task, attempt and
    action. Anything else is refused with an audit event on the *requesting* task (case M7); nothing changes.'''
    confirmation = _own_confirmation(db, tenant_id, user_id, confirmation_id)
    digest = action_digest(kind, params, target)
    mismatched = [
        name for name, same in (
            ('task', confirmation.task_id == task_id), ('attempt', confirmation.attempt == attempt),
            ('device', confirmation.device_id == device_id), ('action', confirmation.action_digest == digest),
        ) if not same
    ]
    task = authoritative_task(db, tenant_id, task_id)
    if task is None or task.user_id != user_id:
        mismatched.append('task_record')  # a voucher is only ever good for a real task of this user (052 F02)
    else:
        mismatched += [name for name in _task_mismatches(task, device_id, attempt, kind, params, target) if name not in mismatched]
    linkable = task is not None and task.user_id == user_id  # never let a refusal claim a task that is not already this user's
    if mismatched:
        _refuse(
            db, confirmation, user_id=user_id, task_id=task_id, attempt=attempt, stage='voucher_rejected',
            reason='binding_mismatch:' + ','.join(mismatched), status_code=403, code='confirmation.binding_mismatch',
            detail='确认凭证与当前任务、尝试、设备或动作不符', link=linkable,
        )
    refusal = dict(user_id=user_id, task_id=task_id, attempt=attempt, stage='voucher_rejected', link=linkable)
    if confirmation.status in (PENDING, APPROVED) and _aware(confirmation.expires_at) <= utc_now():
        _mark_expired(db, confirmation, user_id)
        _refuse(db, confirmation, reason='expired', status_code=403, code='confirmation.expired', detail='确认凭证已过期', **refusal)
    if confirmation.status == PENDING:
        _refuse(db, confirmation, reason='not_decided', status_code=409, code='confirmation.not_decided', detail='确认尚未批准', **refusal)
    if confirmation.status != APPROVED:
        _refuse(
            db, confirmation, reason=confirmation.status, status_code=403, code=f'confirmation.{confirmation.status}',
            detail=f'确认凭证不可用（{confirmation.status}）', **refusal,
        )
    if not _task_open(task):
        _refuse(db, confirmation, reason='task_closed', status_code=409, code='confirmation.task_closed', detail='任务已结束，凭证不再有效', **refusal)
    return confirmation


def revoke_confirmations(
    db: Session, *, tenant_id: UUID, reason: str, actor_user_id: UUID | None = None,
    user_id: UUID | None = None, device_id: UUID | None = None, task_id: UUID | None = None,
) -> int:
    '''Withdraw authority (PLAN 3.3): every pending or approved confirmation of the user or device becomes revoked, so a later approval
    or a voucher check is refused. The caller commits with the change that revoked the authority.'''
    statement = select(CrossEndConfirmation).where(
        CrossEndConfirmation.tenant_id == tenant_id, CrossEndConfirmation.status.in_((PENDING, APPROVED)),
    ).with_for_update()
    if user_id is not None:
        statement = statement.where(CrossEndConfirmation.user_id == user_id)
    if device_id is not None:
        statement = statement.where(CrossEndConfirmation.device_id == device_id)
    if task_id is not None:
        statement = statement.where(CrossEndConfirmation.task_id == task_id)
    rows = list(db.scalars(statement))
    for confirmation in rows:
        previous = confirmation.status
        confirmation.status = REVOKED
        confirmation.revoked_reason = reason[:40]
        confirmation.updated_at = utc_now()
        record_task_audit(
            db, tenant_id=tenant_id, task_id=confirmation.task_id, owner_user_id=confirmation.user_id, actor_user_id=actor_user_id,
            source='server', stage='confirmation_revoked', attempt=confirmation.attempt, confirmation_id=confirmation.id,
            extra={'reason': reason, 'previous_status': previous},
        )
    return len(rows)

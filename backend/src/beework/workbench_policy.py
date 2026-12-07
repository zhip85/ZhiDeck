"""Workbench effective policy, revocation cascade and offline grants (T-203/BC-01-B; PLAN 3.3).

The effective policy of a device is computed by the server, never by the client:

    effective = management tier L1 ceiling ∩ management tier L2 enterprise policy ∩ management tier L3 self-restriction

Each tier below the top can only narrow what the tier above allows; a write that would widen is refused (AC-BC01B-1). Every
accepted write appends a change event and so moves ``policy_version``, and the effective policy read afterwards carries the new
version (AC-BC01B-2). Nothing is cached: the effective policy is recomputed from the rows on every read.

What a policy holds. The vocabulary is the one the Workbench client's local policy engine already enforces
(``workbench/src-tauri/src/policy.rs`` on ``task/T-186-wb01``), not an invention of this module:

* ``allowed_directories`` - directories local file and command actions may touch.
* ``allowed_actions``    - action kinds the device may run: ``file.read``, ``file.write``, ``file.delete``, ``command.exec``.
* ``max_confirm_level`` - highest confirmation level (L0-L3) that may be dispatched.
* ``offline_allowed``    - whether the device may act on a signed offline grant while it cannot reach the server.

Parameters the PLAN leaves to product confirmation are named constants below, set to the PLAN's proposed values.
"""

import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import (
    decode_dss_signature,
    encode_dss_signature,
)
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
    load_pem_private_key,
    load_pem_public_key,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from beework import device_task_service
from beework.api.conventions import ApiError
from beework.cross_end_service import revoke_confirmations
from beework.models import AuditEvent, Membership, Tenant, utc_now
from beework.models.device_tasks import DeviceTask, WorkbenchDevice
from beework.models.devices import DeviceCertificate
from beework.models.workbench_policy import (
    OfflineGrant,
    PolicyCeiling,
    PolicyChangeEvent,
    PolicyEnterprise,
    PolicySelfRestriction,
    PolicySigningKey,
)
from beework.schemas.workbench_policy import PolicyDocument

# -- constants that await product confirmation (PLAN 3.6 and section 11) --------------------------------------
# P-03: the offline authorisation grace period. Proposed value 24 h; no grant is signed for longer.
OFFLINE_GRACE = timedelta(hours=24)
# Which actions an offline device may run is 待产品确认 (PLAN section 11). Until product names them the server signs a grant that
# allows NO action: the client then has nothing to rely on offline, which is what 3.3 asks for when no valid snapshot exists
# ("没有有效快照时只等待在线校验"). Naming the actions here is the only change needed once product decides.
OFFLINE_ACTIONS: frozenset[str] = frozenset()
# Highest confirmation level an offline grant may carry. L0 = read-only and automatic.
OFFLINE_MAX_CONFIRM_LEVEL = "L0"

ACTION_KINDS = ("file.read", "file.write", "file.delete", "command.exec")
CONFIRM_LEVELS = ("L0", "L1", "L2", "L3")
GLOBAL = "global"


# -- documents ------------------------------------------------------------------------------------------


def normalize(document: dict) -> dict:
    """Canonical form of a policy document: sorted, de-duplicated."""
    return {
        "allowed_directories": sorted({d.strip() for d in document.get("allowed_directories", []) if d.strip()}),
        "allowed_actions": sorted({a for a in document.get("allowed_actions", []) if a}),
        "max_confirm_level": document.get("max_confirm_level", "L3"),
        "offline_allowed": bool(document.get("offline_allowed", False)),
    }


def validate(document: dict) -> dict:
    """Validate what a tier wrote: unknown keys, unknown action kinds and malformed directories are refused."""
    unknown = set(document) - set(PolicyDocument.model_fields)
    if unknown:
        raise ApiError(422, "policy.invalid", f"策略包含不支持的项：{'、'.join(sorted(unknown))}")
    normalized = normalize(document)
    bad_actions = [a for a in normalized["allowed_actions"] if a not in ACTION_KINDS]
    if bad_actions:
        raise ApiError(422, "policy.invalid", f"不支持的动作：{'、'.join(bad_actions)}")
    if normalized["max_confirm_level"] not in CONFIRM_LEVELS:
        raise ApiError(422, "policy.invalid", "确认级别上限必须是 L0～L3 之一")
    for directory in normalized["allowed_directories"]:
        if "\x00" in directory or not directory.startswith("/") or len(directory) > 1024 or _lexical(directory, None) is None:
            raise ApiError(422, "policy.invalid", "目录白名单必须是绝对路径")
    normalized["allowed_directories"] = sorted({_lexical(directory, None) for directory in normalized["allowed_directories"]})
    if normalized["allowed_actions"] and not normalized["allowed_directories"]:
        raise ApiError(422, "policy.invalid", "允许了动作却没有可访问的目录")
    if normalized["offline_allowed"] and not OFFLINE_ACTIONS & set(normalized["allowed_actions"]):
        raise ApiError(422, "policy.offline_scope_undefined", "产品尚未确认可离线执行的动作范围，暂不能开启离线授权")
    return normalized


def intersection(*documents: dict) -> dict:
    """``a ∩ b``: every field keeps only what every document allows; ``max_confirm_level`` keeps the lower (earlier) level."""
    result = normalize(documents[0])
    for other in documents[1:]:
        other = normalize(other)
        result = {
            "allowed_directories": sorted({
                directory for left in result["allowed_directories"] for right in other["allowed_directories"]
                for directory in (left, right) if _within(left, directory) and _within(right, directory)
            }),
            "allowed_actions": sorted(set(result["allowed_actions"]) & set(other["allowed_actions"])),
            "max_confirm_level": min(result["max_confirm_level"], other["max_confirm_level"]),
            "offline_allowed": result["offline_allowed"] and other["offline_allowed"],
        }
    return result


def widened_by(before: dict, after: dict) -> list[str]:
    """The fields of ``after`` that allow more than ``before``; empty when ``after`` only narrows or stays the same."""
    before, after = normalize(before), normalize(after)
    wider = []
    if any(not any(_within(parent, path) for parent in before["allowed_directories"]) for path in after["allowed_directories"]):
        wider.append("allowed_directories")
    if not set(after["allowed_actions"]) <= set(before["allowed_actions"]):
        wider.append("allowed_actions")
    if after["allowed_actions"] and after["max_confirm_level"] > before["max_confirm_level"]:
        wider.append("max_confirm_level")
    if after["offline_allowed"] and not before["offline_allowed"]:
        wider.append("offline_allowed")
    return wider


def deny_all() -> dict:
    return normalize({})


def check_scope(db: Session, scope: str) -> UUID | None:
    """A ceiling scope path parameter: ``global`` or the id of an existing tenant; anything else is 404 (M2). Returns the tenant
    id, or ``None`` for the global ceiling."""
    if scope == GLOBAL:
        return None
    try:
        tenant_id = UUID(scope)
    except ValueError:
        raise ApiError(404, "not_found", "未找到指定企业") from None
    if db.get(Tenant, tenant_id) is None:
        raise ApiError(404, "not_found", "未找到指定企业")
    return tenant_id


def locked_tenants(db: Session, tenant_id: UUID | None) -> list[UUID]:
    """The tenants whose locks a ceiling write must hold before it changes anything: the one tenant, or every tenant in a fixed
    order for the global ceiling, so two ceiling writes cannot deadlock."""
    if tenant_id is not None:
        return [tenant_id]
    return list(db.scalars(select(Tenant.id).order_by(Tenant.id)).all())


def current_version(db: Session, tenant_id: UUID) -> int:
    """The tenant's ``policy_version``: the number of change events it has."""
    return db.scalar(
        select(func.max(PolicyChangeEvent.policy_version)).where(PolicyChangeEvent.tenant_id == tenant_id)
    ) or 0


def ceiling_of(db: Session, tenant_id: UUID) -> dict:
    """Management tier L1 as it applies to one tenant: the global ceiling narrowed by the tenant's own ceiling row. A tenant with
    no ceiling row anywhere is denied everything: the platform has not authorised Workbench for it."""
    documents = [
        row.document for row in db.scalars(
            select(PolicyCeiling).where(PolicyCeiling.scope.in_((GLOBAL, str(tenant_id))))
        ).all()
    ]
    return intersection(*documents) if documents else deny_all()


def effective(db: Session, tenant_id: UUID, device_id: UUID, user_id: UUID | None = None) -> tuple[dict, int, list[str]]:
    """``(document, policy_version, management tiers that wrote a policy)`` of one device."""
    documents, tiers = [ceiling_of(db, tenant_id)], ["L1"]
    enterprise = db.scalar(select(PolicyEnterprise).where(PolicyEnterprise.tenant_id == tenant_id))
    documents.append(enterprise.document if enterprise is not None else deny_all())
    if enterprise is not None:
        tiers.append("L2")
    if user_id is None:
        device = db.get(WorkbenchDevice, device_id)
        user_id = device.user_id if device is not None else None
    own = db.scalar(
        select(PolicySelfRestriction).where(
            PolicySelfRestriction.tenant_id == tenant_id, PolicySelfRestriction.device_id == device_id,
            PolicySelfRestriction.user_id == user_id,
        )
    )
    if own is not None:
        documents.append(own.document)
        tiers.append("L3")
    return intersection(*documents), current_version(db, tenant_id), tiers


# -- change log -----------------------------------------------------------------------------------------


def _log(
    db: Session, tenant_id: UUID, *, mgmt_tier: str, document: dict, device_id: UUID | None = None, user_id: UUID | None = None,
    reason: str | None = None,
) -> int:
    """Append one change event with the next ``policy_version`` of the tenant; returns that version.

    The caller holds the tenant lock and commits. ``document`` is what was written at the tier (for a member revocation, the
    reason of the change and no document); it records the write, it is not the effective policy of any device.
    """
    version = current_version(db, tenant_id) + 1
    db.add(PolicyChangeEvent(
        tenant_id=tenant_id, policy_version=version, mgmt_tier=mgmt_tier, device_id=device_id, user_id=user_id,
        reason=reason, document=normalize(document),
    ))
    db.flush()
    return version


def _audit(db: Session, tenant_id: UUID | None, actor_user_id: UUID | None, action: str, *, result: str = "success", target_user_id: UUID | None = None, **details) -> None:
    db.add(AuditEvent(
        tenant_id=tenant_id, actor_user_id=actor_user_id, target_user_id=target_user_id, action=action, result=result,
        details={key: str(value) for key, value in details.items() if value is not None},
    ))


def _refuse_write(db: Session, tenant_id: UUID | None, *, mgmt_tier: str, actor_user_id: UUID | None, status: int, code: str, detail: str, **details) -> None:
    """Refuse a policy write. Nothing of the refused write may stay behind, so the session is rolled back first and only then is the
    refusal audited and committed: the refusal is evidence and must survive the error response."""
    db.rollback()
    _audit(
        db, tenant_id, actor_user_id, "policy.write_refused", result="failure", mgmt_tier=mgmt_tier, code=code, **details,
    )
    db.commit()
    raise ApiError(status, code, detail)


def _apply(db: Session, row, document: dict, *, expected: int | None, updated_by: str) -> int:
    """Write ``document`` into a versioned policy row the caller holds a lock on; returns the row's new ``row_version``.
    A stale ``row_version`` is a 409 and changes nothing, so a write that loses a race never overwrites the winner. The API layer
    requires the version for a row that already exists (optimistic locking, RUL-005); a row created in this call has nothing to be
    stale against, so nothing is compared for it."""
    if row.row_version and expected is not None:  # a fresh row (version 0) has nothing to be stale against
        from beework.api.conventions import check_row_version

        check_row_version(row, expected, db)
    row.document = document
    row.row_version = (row.row_version or 0) + 1
    row.updated_by = updated_by
    db.flush()
    return row.row_version


# -- management tier L1: the ceiling the platform sets ----------------------------------------------------


def set_ceiling(
    db: Session, *, scope: str, document: dict, actor_user_id: UUID, actor_name: str, row_version: int | None,
    affected: list[UUID],
) -> tuple[PolicyCeiling, int]:
    """Set the ceiling of ``scope`` (``global`` or a tenant id). Returns ``(row, new row_version)``.

    The caller holds the locks and commits. The platform is the top tier, so a ceiling may go up or down: there is nothing above
    it to widen against. Lowering it narrows every tenant under it at once; raising it raises no enterprise policy, because an
    enterprise policy keeps only what the tenant admin wrote inside the old ceiling.
    """
    document = validate(document)
    tenant_id = None if scope == GLOBAL else UUID(scope)
    if tenant_id is not None and db.get(Tenant, tenant_id) is None:
        raise ApiError(404, "not_found", "未找到指定企业")
    row = db.scalar(select(PolicyCeiling).where(PolicyCeiling.scope == scope).with_for_update())
    # What each affected device may do right now, read BEFORE the ceiling row changes: the baseline the cascade compares against.
    baselines = {each: _effective_by_device(db, each) for each in affected}
    versions_before = {each: current_version(db, each) for each in affected}  # read before the log moves them
    if row is None:
        row = PolicyCeiling(scope=scope, document=document, row_version=0, updated_by=actor_name[:64])
        db.add(row)
    version = _apply(db, row, document, expected=row_version, updated_by=actor_name[:64])
    # A tenant ceiling moves that tenant's version. The global ceiling moves every tenant's, and every tenant must see it:
    # a tenant with no member yet is still under the ceiling. Lowering the ceiling closes what it newly forbids.
    for each in affected:
        _log(db, each, mgmt_tier="L1", document=ceiling_of(db, each))
        _cascade(db, each, baselines[each], actor_user_id=actor_user_id, version_before=versions_before[each])
    return row, version


# -- management tier L2: the enterprise policy ------------------------------------------------------------


def set_enterprise(
    db: Session, *, tenant_id: UUID, document: dict, actor_user_id: UUID, actor_name: str, row_version: int | None,
) -> tuple[PolicyEnterprise, int, tuple[int, int]]:
    """Set the enterprise policy of a tenant. Returns ``(row, new row_version, (tasks closed, offline grants withdrawn))``.

    The caller holds the tenant lock and commits. The tenant admin may grant anything inside the ceiling and may take it back;
    a document that allows more than the ceiling allows is refused and audited (AC-BC01B-1: ``管理层级 L2 在上限内放权``).
    Taking something back narrows the effective policy of every employee at once and re-checks what was already queued.
    """
    document = validate(document)
    row = db.scalar(select(PolicyEnterprise).where(PolicyEnterprise.tenant_id == tenant_id).with_for_update())
    wider = widened_by(ceiling_of(db, tenant_id), document)
    if wider:
        _refuse_write(
            db, tenant_id, mgmt_tier="L2", actor_user_id=actor_user_id, status=409, code="policy.widens",
            detail=f"企业策略超出平台上限，不能放宽：{'、'.join(wider)}", fields=",".join(wider),
        )
    before = _effective_by_device(db, tenant_id)  # per device, self-restriction included, as it is right now
    version_before = current_version(db, tenant_id)
    if row is None:
        row = PolicyEnterprise(tenant_id=tenant_id, document=document, row_version=0, updated_by=actor_name[:64])
        db.add(row)
    version = _apply(db, row, document, expected=row_version, updated_by=actor_name[:64])
    _log(db, tenant_id, mgmt_tier="L2", document=document)
    outcome = _cascade(db, tenant_id, before, actor_user_id=actor_user_id, version_before=version_before)
    return row, version, outcome


def _effective_by_device(db: Session, tenant_id: UUID) -> dict[UUID, dict]:
    """``{device_id: effective policy}`` of every active device of the tenant, each with its owner's self-restriction."""
    return {
        device.id: effective(db, tenant_id, device.id, device.user_id)[0]
        for device in db.scalars(
            select(WorkbenchDevice).where(WorkbenchDevice.tenant_id == tenant_id, WorkbenchDevice.status == "active")
        ).all()
    }


# -- management tier L3: the employee's own restriction ---------------------------------------------------


def set_self_restriction(
    db: Session, *, tenant_id: UUID, device_id: UUID, user_id: UUID, document: dict, actor_name: str, row_version: int | None,
) -> tuple[PolicySelfRestriction, int, tuple[int, int]]:
    """Narrow one of the employee's own devices. Returns ``(row, new row_version, (tasks closed, offline grants withdrawn))``.

    The caller holds the tenant lock and commits.

    The employee may only give things up (AC-BC01B-1: ``管理层级 L3 只能收窄``). The baseline is what this device may do right now,
    ceiling and enterprise policy and the employee's earlier restriction included: writing over an earlier restriction must not
    hand back what was given up before. Anything wider is refused and audited.
    """
    document = validate(document)
    row = db.scalar(
        select(PolicySelfRestriction).where(
            PolicySelfRestriction.tenant_id == tenant_id, PolicySelfRestriction.device_id == device_id,
            PolicySelfRestriction.user_id == user_id,
        ).with_for_update()
    )
    current = effective(db, tenant_id, device_id, user_id)[0]
    wider = widened_by(current, document)
    if wider:
        _refuse_write(
            db, tenant_id, mgmt_tier="L3", actor_user_id=user_id, status=409, code="policy.widens",
            detail=f"员工只能收窄授权，不能放宽：{'、'.join(wider)}", device_id=device_id, fields=",".join(wider),
        )
    before = {device_id: current}
    version_before = current_version(db, tenant_id)
    if row is None:
        row = PolicySelfRestriction(
            tenant_id=tenant_id, device_id=device_id, user_id=user_id, document=document, row_version=0, updated_by=actor_name[:64],
        )
        db.add(row)
    version = _apply(db, row, document, expected=row_version, updated_by=actor_name[:64])
    _log(db, tenant_id, mgmt_tier="L3", document=document, device_id=device_id, user_id=user_id)
    outcome = _cascade(db, tenant_id, before, actor_user_id=user_id, version_before=version_before, device_id=device_id)
    return row, version, outcome


# -- the cascade: a narrower policy re-checks what was waiting -------------------------------------------


def allows(policy: dict, kind: str, params: dict, confirm_level: str) -> str | None:
    """``None`` when the effective policy allows this action; otherwise the reason it does not (the policy engine's own vocabulary,
    so the server and the Workbench client name a refusal the same way)."""
    if policy["allowed_directories"] == [] and policy["allowed_actions"] == []:
        return "policy_revoked"
    if kind not in policy["allowed_actions"]:
        return "action_kind_not_allowed"
    if confirm_level == "L3" or confirm_level > policy["max_confirm_level"]:
        return "confirm_level_exceeds_policy"
    outside = _targets_outside(kind, params, policy["allowed_directories"])
    return f"target_outside_allowlist:{outside}" if outside else None


_PATH_PARAMS = ("path", "target", "source", "destination")


def _targets_outside(kind: str, params: dict, directories: list[str]) -> str | None:
    """The first path parameter of the action that lies outside ``directories``, compared lexically.

    The client's engine resolves symlinks and checks the real file system; the server can only judge the path as written. That is
    enough to refuse a queued task that plainly leaves the allow-list. It is never enough to admit a task that names no location
    at all (a command with no working directory): the server cannot tell where it would act, so such a task is refused here
    with ``no_target`` and the client engine judges the rest."""
    if not isinstance(params, dict):
        return "params"
    cwd = params.get("cwd") if isinstance(params.get("cwd"), str) else None
    candidates = [
        (name, value)
        for name, value in params.items()
        if isinstance(value, str) and (name in _PATH_PARAMS or name.endswith("_path"))
    ]
    if cwd:
        candidates.append(("cwd", cwd))
    if not candidates:
        return "no_target"
    for name, value in candidates:
        normal = _lexical(value, cwd if name != "cwd" else None)
        if normal is None or not any(_within(directory, normal) for directory in directories):
            return name
    return None


def _lexical(path: str, base: str | None) -> str | None:
    """Resolve ``..`` and ``.`` without touching the file system; ``None`` for a path that climbs above its root."""
    if "\x00" in path or (base and "\x00" in base):
        return None
    joined = path if path.startswith("/") else f"{base.rstrip('/')}/{path}" if base and base.startswith("/") else None
    if joined is None:
        return None
    out: list[str] = []
    for part in joined.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if not out:
                return None
            out.pop()
        else:
            out.append(part)
    return "/" + "/".join(out)


def _within(directory: str, candidate: str) -> bool:
    """Whether ``candidate`` (already lexical and absolute) is ``directory`` itself or below it. ``/`` contains everything."""
    root = directory.rstrip("/")
    return candidate == root or candidate.startswith(root + "/")


def close_for_policy(db: Session, task: DeviceTask, *, actor_user_id: UUID | None, version: int, reason: str) -> None:
    if task.status in device_task_service.WAITING:
        target = "cancelled"
    elif task.status == "running":
        target = "needs_review"
    else:
        target = "rejected"
    device_task_service._move(task, target)
    task.finished_at = utc_now()
    task.reason = f"授权已收窄，按最新策略重新校验未通过（{reason}）"
    device_task_service._audit(
        db, task.tenant_id, actor_user_id, f"device_task.{target}", task_id=task.id, device_id=task.device_id,
        cause="policy_narrowed", status=target, policy_version=version, reason=reason,
    )
    revoke_confirmations(
        db, tenant_id=task.tenant_id, user_id=task.user_id, device_id=task.device_id, task_id=task.id,
        actor_user_id=actor_user_id, reason="policy_narrowed",
    )


def _cascade(
    db: Session, tenant_id: UUID, before: dict[UUID, dict], *, actor_user_id: UUID | None, version_before: int,
    device_id: UUID | None = None,
) -> tuple[int, int]:
    """A policy got narrower: re-check the open tasks of the affected devices against the policy as it is now. Returns
    ``(tasks closed, offline grants withdrawn)``.

    PLAN 3.3: ``仅用户权限被收窄则逐个按最新 policy_version 重新校验，不合规的置「已拒绝」并留审计``; M5 accepts
    ``已拒绝或已取消``. Which of the two a task becomes follows the state machine of SV-01 rather than bypassing it: a task
    still waiting (submitted, queued) can only become cancelled, one already delivered but not started becomes rejected. Both
    carry ``cause=policy_narrowed`` and the ``policy_version`` that refused them.

    Only a task the policy allowed before the write and no longer allows is touched. One that was already outside the policy is
    left to the re-check at delivery, so a later unrelated write does not close it twice in the audit. Offline grants that are
    now behind are withdrawn in the same transaction.
    """
    statement = select(DeviceTask).where(
        DeviceTask.tenant_id == tenant_id,
        DeviceTask.status.in_(device_task_service.ACTIVE),
    ).with_for_update()
    if device_id is not None:
        statement = statement.where(DeviceTask.device_id == device_id)
    version = current_version(db, tenant_id)
    closed = 0
    for task in db.scalars(statement.order_by(DeviceTask.device_seq)).all():
        previous = before.get(task.device_id)
        if previous is None:  # the device was not active when the write began: nothing of it was "allowed before"
            continue
        if allows(previous, task.kind, task.params, task.confirm_level) is not None:
            continue
        reason = allows(effective(db, tenant_id, task.device_id, task.user_id)[0], task.kind, task.params, task.confirm_level)
        if reason is None:
            continue
        close_for_policy(db, task, actor_user_id=actor_user_id, version=version, reason=reason)
        closed += 1
    withdrawn = _withdraw_grants(
        db, tenant_id, actor_user_id=actor_user_id, reason="policy_narrowed",
        before_version=version_before,
    )
    db.flush()
    return closed, len(withdrawn)


# -- offline authorisation snapshots ---------------------------------------------------------------------
#
# PLAN 3.3 step 2: an offline device must verify, with a local signature check, a snapshot the server signed that binds the
# tenant, the user, the device, the policy_version, the allowed action scope and a validity period. The server delivers the
# issuing and the withdrawal (BC-01-B); the local check is the client's (WB-04-A).


def _grant_key(db: Session, tenant_id: UUID):
    """Load or create the tenant signing key while holding its transaction lock."""
    from beework import model_secrets

    row = db.scalar(select(PolicySigningKey).where(PolicySigningKey.tenant_id == tenant_id).with_for_update())
    if row is not None:
        key = load_pem_private_key(model_secrets.decrypt_secret(db, row.encrypted_key).encode("ascii"), password=None)
        return key, row.public_pem
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode("ascii")
    public_pem = key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode("ascii")
    row = PolicySigningKey(tenant_id=tenant_id, encrypted_key=model_secrets.encrypt_secret(db, pem, tenant_id), public_pem=public_pem)
    db.add(row)
    db.flush()
    return key, public_pem


def _canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def issue_grant(
    db: Session, *, tenant_id: UUID, device_id: UUID, user_id: UUID, now: datetime | None = None,
) -> OfflineGrant:
    """Sign one offline authorisation snapshot for a device and return the stored row. The caller holds the tenant lock and commits.

    The snapshot binds tenant, user, device, ``policy_version``, the action scope the effective policy allows offline and the
    expiry. It is issued only while the device and its owner are in authority and the effective policy allows offline execution;
    otherwise 409 and nothing is signed. ``P-03`` bounds the validity; the task token TTL (``P-02``) is the client's to check.
    """
    now = now or utc_now()
    device = db.get(WorkbenchDevice, device_id)
    active_member = db.scalar(
        select(Membership.id).where(Membership.tenant_id == tenant_id, Membership.user_id == user_id, Membership.status == "active")
    )
    if (
        device is None or device.tenant_id != tenant_id or device.user_id != user_id or device.status != "active"
        or active_member is None
    ):
        raise ApiError(409, "policy.device_not_active", "设备、设备主人或其成员身份不在有效授权内，不能签发离线授权")
    policy, version, _tiers = effective(db, tenant_id, device_id, user_id)
    scope = sorted(OFFLINE_ACTIONS & set(policy["allowed_actions"]))
    if not policy["offline_allowed"] or not scope:
        raise ApiError(409, "policy.offline_not_allowed", "当前有效策略不允许离线执行")
    # P-03 bounds the validity, and the grant never outlives the device certificate it was issued under.
    expires_at = now + OFFLINE_GRACE
    certificate_not_after = db.scalar(select(DeviceCertificate.not_after).where(
        DeviceCertificate.id == device_id, DeviceCertificate.tenant_id == tenant_id, DeviceCertificate.user_id == user_id,
        DeviceCertificate.status == "active",
    ))
    if certificate_not_after is None or _aware(certificate_not_after) <= now:
        raise ApiError(401, "policy.device_certificate_invalid", "有效的设备证书是签发离线授权的前提")
    expires_at = min(expires_at, _aware(certificate_not_after))
    grant_id = uuid4()
    payload = {
        "v": 1, "iss": "beework", "kind": "offline_grant", "grant_id": str(grant_id),
        "tenant_id": str(tenant_id), "user_id": str(user_id), "device_id": str(device_id),
        "policy_version": version, "policy": {**policy, "allowed_actions": scope, "max_confirm_level": OFFLINE_MAX_CONFIRM_LEVEL},
        "iat": int(now.timestamp()), "exp": int(expires_at.timestamp()),
    }
    key, _public = _grant_key(db, tenant_id)
    raw = key.sign(_canonical(payload), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(raw)
    fixed = r.to_bytes(32, "big") + s.to_bytes(32, "big")  # P-1363 r||s: what the client's p256 crate reads
    signature = base64.b64encode(fixed).decode("ascii")
    grant = OfflineGrant(
        id=grant_id, tenant_id=tenant_id, device_id=device_id, user_id=user_id, policy_version=version, payload=payload,
        signature=signature, signature_hash=hashlib.sha256(fixed).hexdigest(), expires_at=expires_at,
    )
    db.add(grant)
    db.flush()
    _audit(
        db, tenant_id, user_id, "policy.offline_grant_issued", target_user_id=user_id, device_id=device_id,
        grant_id=grant.id, policy_version=version, expires_at=expires_at.isoformat(),
    )
    return grant


def verify_grant(db: Session, *, tenant_id: UUID, device_id: UUID, user_id: UUID, payload: dict, signature: str, now=None) -> OfflineGrant:
    """The server-side check of a snapshot a device presents (the online half of PLAN 3.3 step 2; M8). Returns the matching row when
    every check passes; otherwise 403 with the reason, audited.

    Checked here, in this order: the signature over exactly ``payload`` with the server's key; that the snapshot is bound to this
    tenant, user and device; that a stored grant with this id and signature exists (so a forged payload with a valid signature over
    something else never passes); that it has not been withdrawn; that neither the validity nor P-03 has run out; that it was signed
    under the policy_version that is current now; and that the device and its owner are still in authority. Anything the device may
    do offline is still capped by the action scope the snapshot carries.
    """
    now = now or utc_now()

    def refuse(reason: str, detail: str, grant: OfflineGrant | None = None) -> None:
        _audit(
            db, tenant_id, user_id, "policy.offline_grant_refused", result="failure", target_user_id=user_id,
            device_id=device_id, grant_id=grant.id if grant is not None else None, reason=reason,
        )
        db.commit()  # the refusal is evidence and must survive the error response
        raise ApiError(403, "policy.offline_grant_refused", detail)

    public_pem = grant_public_key(db, tenant_id)
    if public_pem is None:
        refuse("unknown_grant", "离线授权快照未由服务端签发")
    try:
        fixed = base64.b64decode(signature, validate=True)
        if len(fixed) != 64:
            raise ValueError("signature length")
        r, s = int.from_bytes(fixed[:32], "big"), int.from_bytes(fixed[32:], "big")
        load_pem_public_key(public_pem.encode("ascii")).verify(
            encode_dss_signature(r, s), _canonical(payload), ec.ECDSA(hashes.SHA256()),
        )
    except (InvalidSignature, ValueError, TypeError):
        refuse("signature_invalid", "离线授权快照签名校验失败")
    if (payload.get("tenant_id"), payload.get("user_id"), payload.get("device_id")) != (str(tenant_id), str(user_id), str(device_id)):
        refuse("binding_mismatch", "离线授权快照与本租户、用户或设备不符")
    try:
        grant = db.scalar(
            select(OfflineGrant).where(
                OfflineGrant.tenant_id == tenant_id, OfflineGrant.id == UUID(str(payload.get("grant_id"))),
                OfflineGrant.signature == signature,
            )
        )
    except ValueError:
        grant = None
    if grant is None or grant.payload != payload:
        refuse("unknown_grant", "离线授权快照未由服务端签发", grant)
    if grant.revoked_at is not None:
        refuse("revoked", "离线授权快照已被撤销", grant)
    expires_at = grant.expires_at if grant.expires_at.tzinfo else grant.expires_at.replace(tzinfo=UTC)
    if now >= expires_at or now >= datetime.fromtimestamp(int(payload["exp"]), UTC):
        refuse("expired", "离线授权快照已过期", grant)
    if grant.policy_version != current_version(db, tenant_id):
        refuse("policy_stale", "授权策略已变更，离线授权快照失效", grant)
    device = db.get(WorkbenchDevice, device_id)
    active_member = db.scalar(
        select(Membership.id).where(Membership.tenant_id == tenant_id, Membership.user_id == user_id, Membership.status == "active")
    )
    if device is None or device.status != "active" or active_member is None:
        refuse("device_not_active", "设备或设备主人已不在有效授权内", grant)
    _audit(db, tenant_id, user_id, "policy.offline_grant_verified", device_id=device_id, grant_id=grant.id)
    return grant


def grant_public_key(db: Session, tenant_id: UUID) -> str | None:
    return db.scalar(select(PolicySigningKey.public_pem).where(PolicySigningKey.tenant_id == tenant_id))


def live_grants(db: Session, device: WorkbenchDevice) -> list[OfflineGrant]:
    """The device's offline grants that are neither withdrawn nor expired, oldest first."""
    now = utc_now()
    return [
        grant for grant in db.scalars(
            select(OfflineGrant).where(
                OfflineGrant.tenant_id == device.tenant_id, OfflineGrant.device_id == device.id,
                OfflineGrant.revoked_at.is_(None), OfflineGrant.policy_version == current_version(db, device.tenant_id),
            ).order_by(OfflineGrant.created_at)
        ).all()
        if _aware(grant.expires_at) > now
    ]


def revoked_grants(db: Session, device: WorkbenchDevice) -> list[UUID]:
    return list(db.scalars(select(OfflineGrant.id).where(
        OfflineGrant.tenant_id == device.tenant_id,
        OfflineGrant.device_id == device.id,
        OfflineGrant.revoked_at.is_not(None),
        OfflineGrant.expires_at > utc_now(),
    ).order_by(OfflineGrant.revoked_at, OfflineGrant.id)))


def revoke_grants(db: Session, device: WorkbenchDevice, *, reason: str | None, actor_user_id: UUID) -> list[UUID]:
    return _withdraw_grants(
        db, device.tenant_id, device_id=device.id, actor_user_id=actor_user_id, reason=reason or "admin_revoked",
    )


def revoke_device_grants(
    db: Session, tenant_id: UUID, device_id: UUID, *, actor_user_id: UUID | None, reason: str,
) -> int:
    """Withdraw every live offline grant of one device, in the caller's transaction; returns how many. The device-revocation
    cascade (BC-01-A ``device_service.revoke``) calls this: a revoked device must not keep a snapshot it could act on offline."""
    return len(_withdraw_grants(db, tenant_id, device_id=device_id, actor_user_id=actor_user_id, reason=reason))


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _withdraw_grants(
    db: Session, tenant_id: UUID, *, device_id: UUID | None = None, user_id: UUID | None = None,
    actor_user_id: UUID | None = None, reason: str, before_version: int | None = None,
) -> list[UUID]:
    """Withdraw the live offline grants of a device or a user in this transaction; returns their IDs. A policy that moved on
    (``before_version``) withdraws only the grants signed under an older ``policy_version``; an explicit revocation withdraws all
    live ones. Every withdrawal is audited with the reason, so the reconnect handshake can tell the device what it must drop."""
    # Grants are withdrawn only when a policy write moved the version on: one signed under the version that is current after
    # the write is exactly what the device may do now. ``before_version`` is the version before the write.
    now = utc_now()
    statement = select(OfflineGrant).where(
        OfflineGrant.tenant_id == tenant_id, OfflineGrant.revoked_at.is_(None), OfflineGrant.expires_at > now,
    ).with_for_update()
    if device_id is not None:
        statement = statement.where(OfflineGrant.device_id == device_id)
    if user_id is not None:
        statement = statement.where(OfflineGrant.user_id == user_id)
    if before_version is not None:
        statement = statement.where(OfflineGrant.policy_version <= before_version)
    withdrawn = []
    for grant in db.scalars(statement).all():
        grant.revoked_at, grant.revoked_by = now, actor_user_id
        _audit(
            db, tenant_id, actor_user_id, "policy.offline_grant_revoked", target_user_id=grant.user_id,
            device_id=grant.device_id, grant_id=grant.id, policy_version=grant.policy_version, reason=reason,
        )
        withdrawn.append(grant.id)
    return withdrawn


# -- revocation cascade: authority withdrawn from above reaches everything below ---------------------------
#
# "吊销自上而下即时生效" (PLAN 1.3). BC-01-A already cascades a *device* revocation (certificate -> channel -> tasks ->
# confirmations). What it left open (its round-2 note 4) is the cascade of a *member* losing authority: suspending or removing
# a member, or changing the member's role. Before BC-01-B those revoked confirmations only; the open channel, the channel token
# and the offline grants stayed alive.

MEMBER_REASONS = ("member_suspended", "member_removed", "role_changed")


def log_member_revocation(db: Session, tenant_id: UUID, *, user_id: UUID, reason: str) -> tuple[dict, int]:
    """Record that a member's authority changed and return ``(the member's devices' effective policies before, new policy_version)``.

    Suspending, removing or re-roling a member changes no policy document, but it changes what the member's devices may do, so
    it is one change event like any other: ``policy_version`` moves on (AC-BC01B-2) and the event names the member. Call it BEFORE
    the membership row changes, so the returned baseline is what the devices were allowed until now; ``cascade_member`` compares
    against it. The caller holds the tenant lock and commits.
    """
    if reason not in MEMBER_REASONS:
        raise ValueError(f"unknown member revocation reason: {reason}")
    before = _effective_by_member(db, tenant_id, user_id)
    version = _log(db, tenant_id, mgmt_tier="L2", document=deny_all(), user_id=user_id, reason=reason)
    return before, version


def _effective_by_member(db: Session, tenant_id: UUID, user_id: UUID) -> dict[UUID, dict]:
    """``{device_id: effective policy}`` of the active devices of one member, each with its own self-restriction."""
    return {
        device.id: effective(db, tenant_id, device.id, user_id)[0]
        for device in db.scalars(
            select(WorkbenchDevice).where(
                WorkbenchDevice.tenant_id == tenant_id, WorkbenchDevice.user_id == user_id, WorkbenchDevice.status == "active",
            )
        ).all()
    }


def cascade_member(
    db: Session, *, tenant_id: UUID, user_id: UUID, reason: str, actor_user_id: UUID | None, revoke_devices: bool,
    before: dict[UUID, dict], version: int,
) -> dict[str, int]:
    """Cut a member's authority downwards, in the caller's transaction. Returns what was cut.

    ``revoke_devices``: a suspended or removed member loses every device for good. The certificate is revoked exactly as if an
    admin had revoked it one by one (BC-01-A ``device_service.revoke``): next handshake refused, open channel closed, tasks
    closed. A member whose role merely changed keeps the certificates, but every channel token is cleared, so the device must
    handshake again and is then judged by the handshake and the effective policy; this is PLAN 3.3 "仅用户权限被收窄则逐个按最新
    policy_version 重新校验". Whether the new role may use Workbench is not decided here.
    """
    from beework import device_service

    outcome = {"devices": 0, "tasks_closed": 0, "confirmations_revoked": 0, "grants_withdrawn": 0}
    certificates = db.scalars(
        select(DeviceCertificate).where(
            DeviceCertificate.tenant_id == tenant_id, DeviceCertificate.user_id == user_id, DeviceCertificate.status == "active",
        ).order_by(DeviceCertificate.id).with_for_update()
    ).all()
    for certificate in certificates:
        if not revoke_devices:
            channel = db.scalar(
                select(WorkbenchDevice).where(WorkbenchDevice.id == certificate.id)
                .with_for_update().execution_options(populate_existing=True)
            )
            if channel is None or channel.tenant_id != tenant_id or channel.status != "active":
                continue
            channel.token_hash = None  # the old channel token is refused at once; only a new handshake hands out a new one
            outcome["devices"] += 1
            continue
        outcome["devices"] += 1
        outcome["tasks_closed"] += device_service.revoke(db, certificate, actor_user_id=actor_user_id, reason=reason)[0]
    # Open tasks of the devices that keep their certificate: re-checked against the policy as it is now.
    outcome["tasks_closed"] += _cascade(db, tenant_id, before, actor_user_id=actor_user_id, version_before=version - 1)[0]
    outcome["confirmations_revoked"] = revoke_confirmations(
        db, tenant_id=tenant_id, reason=reason, actor_user_id=actor_user_id, user_id=user_id,
    )
    outcome["grants_withdrawn"] = len(_withdraw_grants(
        db, tenant_id, user_id=user_id, actor_user_id=actor_user_id, reason=reason,
    ))
    _audit(db, tenant_id, actor_user_id, "policy.revoked", target_user_id=user_id, reason=reason, policy_version=version, **outcome)
    return outcome


def invalidate_member_role(db: Session, *, tenant_id: UUID, user_id: UUID, actor_user_id: UUID) -> None:
    if db.scalar(select(WorkbenchDevice.id).where(
        WorkbenchDevice.tenant_id == tenant_id, WorkbenchDevice.user_id == user_id, WorkbenchDevice.status == "active",
    ).limit(1)) is None:
        return
    before, version = log_member_revocation(db, tenant_id, user_id=user_id, reason="role_changed")
    cascade_member(
        db, tenant_id=tenant_id, user_id=user_id, reason="role_changed",
        actor_user_id=actor_user_id, revoke_devices=False, before=before, version=version,
    )

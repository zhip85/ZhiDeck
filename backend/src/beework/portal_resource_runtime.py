"""Fail-closed portal employee authorization, shared by retrieval, tools and HITL."""

import time
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from beework import portal_resources as resources
from beework.errors import ApiError
from beework.models import Membership, Tenant, User
from beework.models.assistants import Assistant
from beework.models.capability_registry import CapabilityEntry
from beework.models.conversations import Conversation, EndUser
from beework.models.portal import PortalApp
from beework.models.portal_resources import PortalResourceAccess
from beework.models.runtime import Run
from beework.portal_seat_service import has_seat
from beework.rbac import organization_subtree


def context(db, tenant_id, run_id):
    """Only persisted server-owned run/conversation/end-user links establish a principal."""
    run = db.get(Run, run_id, populate_existing=True) if run_id else None
    if run is None:
        return None
    identity = db.get(Assistant, run.assistant_id)
    if run.source != "portal" and (identity is None or identity.status != "builtin"):
        return None
    conversation = (
        db.get(Conversation, run.conversation_id, populate_existing=True)
        if run.conversation_id
        else None
    )
    if conversation is None or conversation.tenant_id != tenant_id or run.tenant_id != tenant_id:
        raise ApiError(403, "portal.resource_denied", "资源不可用")
    snap = conversation.portal_agent_snapshot or {}
    if snap.get("kind") != "builtin":
        assistant = db.get(Assistant, run.assistant_id)
        return ({}, None, snap) if assistant and assistant.status == "builtin" else None
    owner = db.get(EndUser, conversation.end_user_id) if conversation.end_user_id else None
    try:
        user_id = (
            UUID(owner.external_id)
            if owner
            and owner.tenant_id == tenant_id
            and owner.channel_type in ("portal", "portal_test")
            else None
        )
    except ValueError:
        user_id = None
    member = db.scalar(
        select(Membership)
        .where(
            Membership.tenant_id == tenant_id,
            Membership.user_id == user_id,
            Membership.status == "active",
        )
        .execution_options(populate_existing=True)
    )
    user = db.get(User, user_id, populate_existing=True) if user_id else None
    tenant = db.get(Tenant, tenant_id, populate_existing=True)
    from beework.tenant_access import tenant_access_mode

    if (
        not member
        or not user
        or not user.is_active
        or conversation.deleted_at
        or run.cancel_requested
        or not tenant
        or tenant_access_mode(tenant.status, member.role) != "full"
        or not has_seat(db, member)
    ):
        raise ApiError(403, "portal.resource_denied", "资源不可用")
    from beework.portal_agent_runtime import model_for

    model_for(db, tenant_id, {"model_id": snap["model_id"], "model_explicit": True})
    frozen = {b["entry_id"]: b for b in snap.get("resources", {}).get("bindings", [])}
    return frozen, member, snap


def visible_to_member(db, member):
    """Resources the employee may actually use now, for the enterprise-AI app picker.

    Same fail-closed checks as ``allowed_bindings`` (policy, ACL, org scope, app audience, source availability), but
    evaluated for the signed-in member rather than a frozen run. Returns ``(entry, binding)`` pairs.
    """
    policy = resources.policy(db)
    if not policy.enabled:
        return []
    version = resources.live(db, member.tenant_id)
    if version is None:
        return []
    from beework import portal_service

    found = []
    for binding in version.config["bindings"]:
        try:
            entry_id = UUID(str(binding["entry_id"]))
        except (KeyError, TypeError, ValueError):
            continue
        entry = db.get(CapabilityEntry, entry_id, populate_existing=True)
        if entry is None or entry.tenant_id != member.tenant_id or entry.removed_at is not None:
            continue
        if entry.kind not in policy.allowed_kinds:
            continue
        acl = db.get(PortalResourceAccess, (member.tenant_id, entry_id), populate_existing=True)
        # No access row is the default grant to every employee; a row can narrow or revoke it.
        if acl is not None and not acl.enabled:
            continue
        if acl is not None and acl.audience == "admins" and member.role != "tenant_admin":
            continue
        if acl is not None and acl.audience == "orgs":
            orgs = set()
            for value in acl.organization_ids:
                orgs.update(organization_subtree(db, member.tenant_id, UUID(str(value))))
            if member.organization_id not in orgs:
                continue
        if entry.kind == "agent":
            try:
                app = db.get(PortalApp, UUID(str(binding.get("app_id"))))
            except (TypeError, ValueError):
                continue
            if app is None or not portal_service.in_audience(db, member, app):
                continue
        try:
            if entry.kind in resources.FEATURES:
                resources.ensure_entitlement(db, member.tenant_id, resources.FEATURES[entry.kind])
            if not resources.available(db, member.tenant_id, entry, binding):
                continue
        except ApiError:
            continue
        found.append((entry, binding))
    return found


def allowed_bindings(db, tenant_id, run_id):
    ctx = context(db, tenant_id, run_id)
    if ctx is None:
        return None
    frozen, member, _snap = ctx
    if member is None:
        return {}
    p = resources.policy(db)
    current = resources.live(db, tenant_id)
    selected = {b["entry_id"]: b for b in current.config["bindings"]} if current else {}
    if not p.enabled:
        return {}
    found = {}
    for key, binding in frozen.items():
        if key not in selected or binding.get("app_id") != selected[key].get("app_id"):
            continue
        entry = db.get(CapabilityEntry, UUID(key), populate_existing=True)
        acl = db.get(PortalResourceAccess, (tenant_id, UUID(key)), populate_existing=True)
        if (
            not entry
            or entry.tenant_id != tenant_id
            or entry.kind not in p.allowed_kinds
            or (acl is not None and not acl.enabled)
        ):
            continue
        # No access row means all employees may use the published resource.
        if acl is not None and acl.audience == "admins" and member.role != "tenant_admin":
            continue
        if acl is not None and acl.audience == "orgs":
            orgs = set()
            for org_id in acl.organization_ids:
                orgs.update(organization_subtree(db, tenant_id, UUID(org_id)))
            if member.organization_id not in orgs:
                continue
        if entry.kind == "agent":
            from beework import portal_service

            app = (
                db.get(PortalApp, UUID(binding["app_id"]), populate_existing=True)
                if binding.get("app_id")
                else None
            )
            if app is None or not portal_service.in_audience(db, member, app):
                continue
        try:
            if entry.kind in resources.FEATURES:
                resources.ensure_entitlement(db, tenant_id, resources.FEATURES[entry.kind])
            if not resources.available(db, tenant_id, entry, binding, frozen=True):
                continue
        except ApiError:
            continue
        found[key] = binding
    return found


def filter_entries(db, tenant_id, run_id, entries):
    try:
        allowed = allowed_bindings(db, tenant_id, run_id)
    except ApiError:
        return []
    return entries if allowed is None else [entry for entry in entries if str(entry.id) in allowed]


def authorize_tool(db, ctx, name):
    """Use a new identity map even when an executor retains its session across retries."""
    with Session(bind=db.get_bind()) as fresh:
        _authorize_tool(fresh, ctx, name)


def _authorize_tool(db, ctx, name):
    """Called before lookup/approval and before every actual attempt, including retries."""
    allowed = allowed_bindings(db, ctx.tenant_id, ctx.run_id)
    if allowed is None:
        return
    from beework.tools.policy import entry_for_tool

    entry = entry_for_tool(db, ctx.tenant_id, name)
    if entry is None or str(entry.id) not in allowed:
        raise ApiError(403, "portal.resource_denied", "资源不可用，未执行")
    if entry.kind == "agent" and (ctx.depth > 1 or entry.source_id == ctx.assistant_id):
        raise ApiError(403, "portal.resource_denied", "资源不可用，未执行")


def constrain_approved_execution(db, ctx):
    """Approval waiting time is excluded; actual execution gets a fresh bounded budget."""
    if ctx.approval_id is None:
        return
    with Session(bind=db.get_bind()) as fresh:
        if context(fresh, ctx.tenant_id, ctx.run_id) is None:
            identity = fresh.get(Assistant, ctx.assistant_id) if ctx.assistant_id else None
            if identity is not None and identity.status == "builtin":
                raise ApiError(403, "portal.resource_denied", "资源不可用，未执行")
            return  # Preserve non-portal approval behaviour.
        run = fresh.get(Run, ctx.run_id)
        seconds = min(
            resources.policy(fresh).timeout_seconds,
            run.config.get("limits", {}).get("timeout_seconds", 60),
        )
    deadline = time.monotonic() + seconds
    ctx.deadline = min(ctx.deadline, deadline) if ctx.deadline is not None else deadline
    previous = ctx.check_stop

    def check_stop():
        previous()
        if time.monotonic() >= ctx.deadline:
            from beework.runtime.errors import RunTimedOut

            raise RunTimedOut(seconds)

    ctx.check_stop = check_stop


def reserve_call(db, ctx):
    """One run-wide budget shared by root and leaf tools; approval executes its reserved call."""
    if ctx.approval_id is not None:
        return
    from beework.models import AuditEvent
    from beework.models.portal_resources import PortalResourceBudget

    with Session(bind=db.get_bind()) as fresh:
        principal = context(fresh, ctx.tenant_id, ctx.run_id)
        if principal is None:
            return
        run = fresh.scalar(
            select(Run)
            .where(Run.id == ctx.run_id, Run.tenant_id == ctx.tenant_id)
            .with_for_update()
        )
        if run is None:
            raise ApiError(403, "portal.resource_denied", "资源不可用")
        row = fresh.get(PortalResourceBudget, run.id)
        if row is None:
            row = PortalResourceBudget(run_id=run.id, calls=0)
            fresh.add(row)
        limit = min(
            resources.policy(fresh).max_tool_calls,
            run.config.get("limits", {}).get("max_tool_calls", 20),
        )
        if row.calls >= limit:
            raise ApiError(403, "tool.limit_reached", "本次运行的工具调用已达上限")
        row.calls += 1
        fresh.add(
            AuditEvent(
                tenant_id=ctx.tenant_id,
                actor_user_id=principal[1].user_id if principal[1] else None,
                action="portal_resources.call_reserved",
                details={"run_id": str(run.id), "calls": str(row.calls)},
            )
        )
        fresh.commit()


def filter_bases(db, tenant_id, run_id, bases):
    try:
        allowed = allowed_bindings(db, tenant_id, run_id)
    except ApiError:
        return []
    if allowed is None:
        return bases
    ids = {
        e.source_id
        for e in db.scalars(
            select(CapabilityEntry).where(
                CapabilityEntry.tenant_id == tenant_id,
                CapabilityEntry.kind == "kb",
                CapabilityEntry.id.in_([UUID(i) for i in allowed]),
            )
        )
    }
    return [b for b in bases if b.kb_id in ids]


def constrain_dsl(db, tenant_id, run_id, dsl):
    """Filter before model schemas/recall; execution still rechecks current authorization."""
    allowed = allowed_bindings(db, tenant_id, run_id)
    if allowed is None:
        return dsl
    from beework import capability_registry as registry
    from beework.intent_service import config_from_dsl

    entries = [i.entry for i in registry.visible_entries(db, tenant_id, config_from_dsl(dsl))]
    entries = filter_entries(db, tenant_id, run_id, entries)
    copy = dsl.model_copy(deep=True)
    tools = []
    for mount in copy.tools.mounts:
        matching = [e for e in entries if e.kind != "kb" and e.source_id == mount.capability_id]
        if matching:
            mount.tools = [e.identifier for e in matching if e.identifier]
            tools.append(mount)
    copy.tools.mounts = tools
    copy.knowledge.bases = filter_bases(db, tenant_id, run_id, copy.knowledge.bases)
    p = resources.policy(db)
    copy.limits.max_tool_calls = min(copy.limits.max_tool_calls, p.max_tool_calls)
    copy.limits.timeout_seconds = min(copy.limits.timeout_seconds, p.timeout_seconds)
    return copy


def freeze(db, tenant_id):
    version = resources.live(db, tenant_id)
    return {
        "version_id": str(version.id) if version else None,
        "bindings": version.config["bindings"] if version else [],
    }


def mount_snapshot(db, tenant_id, frozen, dsl):
    """Use existing DSL mounts: no alternate router or tool executor."""
    from beework.capability_registry import MOUNT_KEY
    from beework.knowledge_mounts import resolve_knowledge_bases
    from beework.runtime.dsl import ToolMount

    groups, kb_ids = {}, []
    for binding in frozen["bindings"]:
        entry = db.get(CapabilityEntry, UUID(binding["entry_id"]))
        if not entry or entry.tenant_id != tenant_id:
            continue
        if entry.kind == "kb":
            kb_ids.append(entry.source_id)
        else:
            key = (MOUNT_KEY[entry.kind], entry.source_id)
            groups.setdefault(key, []).append(entry)
    dsl.tools.mounts = [
        ToolMount(
            kind=kind,
            capability_id=source_id,
            tools=[e.identifier for e in entries if e.identifier],
        )
        for (kind, source_id), entries in groups.items()
    ]
    dsl.knowledge.bases = resolve_knowledge_bases(db, tenant_id, kb_ids)
    dsl.oc.intent.enabled = bool(dsl.tools.mounts or dsl.knowledge.bases)
    return dsl


class PortalRetriever:
    """Wrap the existing retriever: recheck before each base search and before returning it."""

    def __init__(self, bind, run, delegate):
        self.bind, self.run, self.delegate = bind, run, delegate

    def retrieve(self, *, tenant_id, query, bases, top_k):
        from beework.runtime.retrieval import RetrievalResult

        modes = []
        # Preserve EngineRetriever's global FAQ-first contract across all authorized bases.
        # Mask the other dataset kind, while retaining per-base checks around every query.
        for kind in ("faq", "document"):
            chunks = []
            for base in bases:
                if not (base.faq_dataset_id if kind == "faq" else base.dataset_id):
                    continue
                with Session(bind=self.bind) as db:
                    authorized = filter_bases(db, tenant_id, self.run.id, [base])
                if not authorized:
                    continue
                scoped = [
                    b.model_copy(update={"dataset_id" if kind == "faq" else "faq_dataset_id": None})
                    for b in authorized
                ]
                result = self.delegate.retrieve(
                    tenant_id=tenant_id, query=query, bases=scoped, top_k=top_k
                )
                with Session(bind=self.bind) as db:
                    if not filter_bases(db, tenant_id, self.run.id, [base]):
                        continue
                chunks.extend(result.chunks)
                modes.append(result.mode)
            if chunks:
                chunks.sort(key=lambda c: c.score, reverse=True)
                return RetrievalResult(chunks=chunks[:top_k], mode="+".join(dict.fromkeys(modes)))
        return RetrievalResult(chunks=[], mode="+".join(dict.fromkeys(modes)) if modes else "none")

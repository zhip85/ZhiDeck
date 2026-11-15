"""Disaster-recovery rebuild of what lives outside PostgreSQL (T-122).

After a point-in-time restore of the BeeWork database the knowledge engine (Dify / RAGFlow) and the AI gateway (LiteLLM) may be
empty, older than the database, or intact. Everything they hold can be derived from BeeWork's own data: the model catalog and the tenant
model environments (gateway), the knowledge bases and their original files (engine datasets). ``rebuild_external`` looks at each one and
queues the work for exactly what is missing, so running it twice, or against a healthy system, changes nothing.

Not covered on purpose: Langfuse traces (observability data, not business data) and the original uploaded files themselves — they live in the
object store, which has its own versioning / replication (docs/ops/backup-restore.md).
"""

import logging
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from beework.gateway_sync import request_environment_sync, request_model_sync
from beework.integrations.knowledge_engine import (
    KnowledgeEngineError,
    engine_configured,
    open_engine,
)
from beework.integrations.litellm import GatewayError, LiteLLMClient, gateway_configured
from beework.knowledge import dataset_name, request_sync
from beework.model_secrets import unseal
from beework.models import PlatformModel, TenantModelEnvironment
from beework.models.knowledge import KnowledgeBase
from beework.worker.queue import job_handler

logger = logging.getLogger(__name__)


class RecoveryIncomplete(RuntimeError):
    """An external system could not be reached; the job fails so it is retried."""


@dataclass
class RebuildReport:
    dry_run: bool = False
    models: int = 0  # catalog entries queued for a gateway sync
    environments_synced: int = 0  # tenant environments queued for a gateway sync
    teams_recreated: int = 0  # …of which the gateway had lost the team
    keys_reissued: int = 0  # …of which the gateway no longer accepted the stored key
    knowledge_bases_rebuilt: int = 0  # datasets missing in the engine: rebuilt from the stored files
    knowledge_bases_intact: int = 0
    problems: list[str] = field(default_factory=list)  # what could not be checked; a non-empty list means "run again later"

    def as_dict(self) -> dict:
        return {key: getattr(self, key) for key in self.__dataclass_fields__}


def _rebuild_gateway(db: Session, tenant_id: UUID | None, report: RebuildReport) -> None:
    if not gateway_configured():
        report.problems.append("AI 网关（LiteLLM）未配置，已跳过模型与租户密钥的重建")
        return
    try:
        with LiteLLMClient() as client:
            if tenant_id is None:  # the catalog is platform-wide
                for model in db.scalars(select(PlatformModel)):
                    report.models += 1
                    if not report.dry_run:
                        request_model_sync(db, model)
            query = select(TenantModelEnvironment)
            if tenant_id is not None:
                query = query.where(TenantModelEnvironment.tenant_id == tenant_id)
            for config in db.scalars(query):
                lost_team = bool(config.gateway_team_id) and not client.team_exists(config.gateway_team_id)
                bad_key = False
                if config.gateway_key_encrypted and not lost_team:
                    try:
                        bad_key = not client.key_works(unseal(config, config.gateway_key_encrypted))
                    except ValueError:  # the sealed key cannot be opened with the current secrets: a new one is the only way out
                        bad_key = True
                if lost_team:
                    report.teams_recreated += 1
                if lost_team or bad_key:
                    report.keys_reissued += 1
                report.environments_synced += 1
                if report.dry_run:
                    continue
                if lost_team:
                    config.gateway_team_id = None
                if lost_team or bad_key:
                    config.gateway_key_encrypted = None  # sync_tenant_environment then creates a team and/or key
                    config.gateway_key_blocked = False
                request_environment_sync(db, config)
    except GatewayError as exc:
        report.problems.append(f"AI 网关不可用：{exc}")


def _rebuild_knowledge(db: Session, tenant_id: UUID | None, report: RebuildReport) -> None:
    query = select(KnowledgeBase).where(KnowledgeBase.deleted_at.is_(None))
    if tenant_id is not None:
        query = query.where(KnowledgeBase.tenant_id == tenant_id)
    engines: dict[str, object] = {}
    try:
        _check_knowledge_bases(db, query, engines, report)
    finally:
        for engine in engines.values():
            engine.__exit__(None, None, None)


def _check_knowledge_bases(db: Session, query, engines: dict[str, object], report: RebuildReport) -> None:
    for kb in db.scalars(query):
        if not engine_configured(kb.engine):
            report.problems.append(f"知识库 {kb.id} 的知识引擎（{kb.engine}）未配置，已跳过")
            continue
        if not kb.engine_dataset_id and not kb.engine_faq_dataset_id:
            continue  # never created: the ordinary reconcile job makes it
        try:
            engine = engines.get(kb.engine)
            if engine is None:
                engine = engines[kb.engine] = open_engine(kb.engine).__enter__()
            missing = False
            if kb.engine_dataset_id and engine.find_dataset(dataset_name(kb)) is None:
                missing = True
            if kb.engine_faq_dataset_id and engine.find_dataset(dataset_name(kb, faq=True)) is None:
                missing = True
        except KnowledgeEngineError as exc:
            report.problems.append(f"知识引擎（{kb.engine}）不可用：{exc}")
            continue
        if not missing:
            report.knowledge_bases_intact += 1
            continue
        report.knowledge_bases_rebuilt += 1
        if not report.dry_run:
            kb.reindexing = True
            request_sync(db, kb, rebuild=True)  # builds new datasets, re-queues every stored document, drops the (missing) old ones


def rebuild_external(db: Session, tenant_id: UUID | None = None, *, dry_run: bool = False) -> RebuildReport:
    """Queue the rebuild of the gateway and knowledge-engine state; ``dry_run`` only reports what it would do."""
    report = RebuildReport(dry_run=dry_run)
    _rebuild_gateway(db, tenant_id, report)
    _rebuild_knowledge(db, tenant_id, report)
    if not dry_run:
        db.commit()
    return report


@job_handler("recovery.rebuild_external")
def rebuild_external_job(db: Session, payload: dict) -> None:
    tenant = payload.get("tenant_id")
    report = rebuild_external(db, UUID(tenant) if tenant else None)
    logger.info("recovery rebuild queued", extra={"report": report.as_dict()})
    if report.problems:
        raise RecoveryIncomplete("; ".join(report.problems)[:500])

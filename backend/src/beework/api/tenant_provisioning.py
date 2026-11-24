"""Platform-only asynchronous tenant creation and durable progress."""
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from beework.api.conventions import ApiError, require_platform_admin
from beework.auth import require_csrf
from beework.db import get_db
from beework.glossary import ensure_industry
from beework.mail import normalize_locale
from beework.models import Tenant, User
from beework.models.jobs import Job
from beework.models.tenant_provisioning import TenantProvisioning
from beework.schemas import CreateTenantRequest
from beework.security import hash_password
from beework.tenant_lifecycle import record_lifecycle_audit
from beework.tenant_profiles import initialize_profile
from beework.tenant_provisioning import STEPS
from beework.worker.queue import enqueue, retry_job

router = APIRouter()


class ProvisioningResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    status: str
    steps: list[str]
    completed: list[str]
    failed_step: str | None
    error: str | None
    can_retry: bool = False


def can_recover(row: TenantProvisioning, job: Job | None) -> bool:
    # A worker crash or failure to persist a checkpoint can leave the durable progress behind the queue state.
    return row.status in {"queued", "running", "failed"} and (job is None or job.status == "dead")


def response(row: TenantProvisioning, db: Session) -> ProvisioningResponse:
    job = db.get(Job, row.job_id) if row.job_id else None
    recoverable = can_recover(row, job)
    return ProvisioningResponse(id=row.id, tenant_id=row.tenant_id, status="failed" if recoverable else row.status, steps=list(STEPS),
                                completed=row.completed,
                                failed_step=row.failed_step or (next((step for step in STEPS if step not in row.completed), None) if recoverable else None),
                                error=row.error or ("[worker_stopped] 开通任务已停止，请点击重试以继续已保存的进度。" if recoverable else None),
                                can_retry=recoverable)


@router.post("/platform/tenant-provisionings", response_model=ProvisioningResponse, status_code=202)
def request_provisioning(payload: CreateTenantRequest, user: User = Depends(require_platform_admin),
                         _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    email = str(payload.admin_email).lower().strip()
    if db.scalar(select(Tenant.id).where(Tenant.slug == payload.slug)):
        raise ApiError(409, "tenant.slug_taken", "企业标识已被使用")
    if db.scalar(select(User.id).where(User.email == email)):
        raise ApiError(409, "tenant.email_taken", "企业管理员邮箱已注册，请使用其他邮箱")
    tenant = Tenant(name=payload.name, slug=payload.slug, status="provisioning", seat_limit=payload.seat_limit,
                    plan=payload.plan, region=payload.region, timezone=payload.timezone, industry=ensure_industry(db, payload.industry))
    try:
        db.add(tenant)
        db.flush()
        initialize_profile(db, tenant, payload.model_dump())
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "tenant.identity_taken", "企业标识或租户编码已被使用") from None
    config = payload.model_dump(mode="json", exclude={"admin_password"})
    config.update(admin_email=email, locale=normalize_locale(user.locale), final_status="trial" if payload.provisioning == "trial" else "active")
    if payload.admin_password:
        config["password_hash"] = hash_password(payload.admin_password)
    row = TenantProvisioning(tenant_id=tenant.id, requested_by=user.id, config=config, completed=[])
    db.add(row)
    db.flush()
    job = enqueue(db, "tenant.provision", {"provision_id": str(row.id)}, tenant_id=tenant.id,
                  idempotency_key=f"tenant.provision:{row.id}")
    db.flush()
    row.job_id = job.id
    record_lifecycle_audit(db, actor_id=user.id, tenant=tenant, action="tenant.provision_requested", details={"provision_id": str(row.id)})
    db.commit()
    return response(row, db)


@router.get("/platform/tenant-provisionings/{provision_id}", response_model=ProvisioningResponse)
def get_provisioning(provision_id: UUID, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    row = db.get(TenantProvisioning, provision_id)
    if row is None:
        raise ApiError(404, "not_found", "未找到开通任务")
    return response(row, db)


@router.post("/platform/tenant-provisionings/{provision_id}/retry", response_model=ProvisioningResponse)
def retry_provisioning(provision_id: UUID, user: User = Depends(require_platform_admin),
                       _: None = Depends(require_csrf), db: Session = Depends(get_db)):
    row = db.scalar(select(TenantProvisioning).where(TenantProvisioning.id == provision_id).with_for_update())
    if row is None:
        raise ApiError(404, "not_found", "未找到开通任务")
    job = db.scalar(select(Job).where(Job.id == row.job_id).with_for_update())
    if not can_recover(row, job):
        raise ApiError(409, "tenant.provision_busy", "任务尚在自动重试或已经完成")
    if job is not None:
        retry_job(db, job)
    else:
        job = enqueue(db, "tenant.provision", {"provision_id": str(row.id)}, tenant_id=row.tenant_id)
        db.flush()
        row.job_id = job.id
    row.status, row.error, row.failed_step = "queued", None, None
    tenant = db.get(Tenant, row.tenant_id)
    record_lifecycle_audit(db, actor_id=user.id, tenant=tenant, action="tenant.provision_retry", details={"provision_id": str(row.id)})
    db.commit()
    return response(row, db)

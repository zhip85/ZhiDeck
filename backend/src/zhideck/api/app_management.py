"""BC-02-C: management tier L1 mounts and management tier L2 ToA access."""

from datetime import datetime
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from zhideck import model_secrets, portal_service, rbac
from zhideck.api.app_registry import stage_app_registration
from zhideck.api.common import lock_tenant
from zhideck.api.conventions import (
    ApiError,
    Page,
    Pagination,
    check_row_version,
    get_pagination,
    require_platform_admin,
    validation_error_handler,
)
from zhideck.auth import get_current_user, require_csrf
from zhideck.db import get_db
from zhideck.integrations import devauto, toa
from zhideck.models import AuditEvent, Membership, Tenant, User, utc_now
from zhideck.models.app_management import DEVAUTO_APP_KEY, TOA_APP_KEY, AppMount
from zhideck.models.app_registry import RegisteredApp
from zhideck.schemas.app_management import (
    InstitutionRef,
    MarketplaceAuditEvent,
    MarketplaceCatalogEntry,
    MarketplaceMountStatus,
    MarketplaceMountWrite,
    Month,
    MountStatus,
    MountWrite,
    ToABindingStatus,
    ToABindingWrite,
    ToAMetric,
    ToAMountWrite,
)
from zhideck.tenant_access import tenant_access_mode

router = APIRouter()
PLATFORM_DEVAUTO_MOUNT = "/platform/tenants/{tenant_id}/app-management/devauto"
PLATFORM_TOA_MOUNT = "/platform/tenants/{tenant_id}/app-management/toa"
MARKETPLACE_PATH = "/platform/marketplace"
MARKETPLACE_MOUNT = "/platform/tenants/{tenant_id}/app-management/{app_key}/marketplace"
WECHAT_APP_KEY = "wechat-official-account"
MARKETPLACE_APPS = {
    TOA_APP_KEY: ("ToA", "operations"),
    DEVAUTO_APP_KEY: ("DevAuto", "automation"),
    WECHAT_APP_KEY: ("企微公众号", "channels"),
}
TOA_MOUNT = "/app-management/toa"
DB = Annotated[Session, Depends(get_db)]
PlatformAdmin = Annotated[User, Depends(require_platform_admin)]
CurrentUser = Annotated[User, Depends(get_current_user)]
TenantViewer = Annotated[Membership, Depends(rbac.require_tenant_permission("toa:view", hide_foreign_tenant=True))]
TenantEditor = Annotated[Membership, Depends(rbac.require_tenant_permission("toa:edit", hide_foreign_tenant=True))]
CSRF = Annotated[None, Depends(require_csrf)]


class WriteOnlyBindingRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def stripped_validation(request: Request) -> Response:
            try:
                return await handle(request)
            except RequestValidationError as exc:
                # Raw error inputs (including extra fields and malformed JSON) may contain the submitted bearer.
                issues = [{key: issue[key] for key in ("loc", "msg", "type")} for issue in exc.errors()]
                # Pydantic locations may also include user-supplied keys.
                for issue in issues:
                    issue["loc"] = tuple(
                        part if part in {"body", "institution_id", "service_bearer", "row_version"} else "field"
                        for part in issue["loc"]
                    )
                return await validation_error_handler(request, RequestValidationError(issues))

        return stripped_validation


def _registered_app(db: Session, app_key: str, *, lock: bool = False) -> RegisteredApp | None:
    statement = select(RegisteredApp).where(RegisteredApp.app_key == app_key)
    return db.scalar(statement.with_for_update() if lock else statement)


def _register_app(db: Session, user: User, app_key: str, name: str) -> RegisteredApp:
    try:
        return stage_app_registration(db, user, app_key, name)
    except IntegrityError:
        # Another first enable or a manual registration can win the unique-key race.
        db.rollback()  # Registration is the first write in the enable transaction.
        app = _registered_app(db, app_key, lock=True)
        if app is not None:
            return app
        if db.scalar(select(RegisteredApp.id).where(func.lower(RegisteredApp.name) == name.lower())) is not None:
            raise ApiError(409, "app.name_taken", f"应用名称 {name} 已被使用，请在应用注册表中处理名称冲突") from None
        raise


def _mount(db: Session, app: RegisteredApp, tenant_id: UUID) -> AppMount | None:
    return db.scalar(select(AppMount).where(AppMount.app_id == app.id, AppMount.tenant_id == tenant_id))


def _platform_status(app: RegisteredApp | None, mount: AppMount | None) -> MountStatus:
    return MountStatus(
        app_status=app.status if app else "unregistered",
        enabled=bool(app and app.status == "active" and mount and mount.enabled),
        bound=bool(mount and mount.institution_id is not None),
        row_version=mount.row_version if mount else 0,
    )


def _authorize_tenant(db: DB, user: CurrentUser, membership: Membership) -> None:
    if user.is_platform_admin:
        raise ApiError(403, "auth.forbidden", "平台管理身份无法访问 ToA 企业数据")
    # A ToA institution corresponds to the whole tenant. Scoped custom roles cannot use the institution token.
    rbac.ensure_organization_scope(membership, None, db)


def _visible_mount(db: DB, user: CurrentUser, membership: TenantViewer) -> AppMount:
    _authorize_tenant(db, user, membership)
    mount = db.scalar(
        select(AppMount).join(RegisteredApp, RegisteredApp.id == AppMount.app_id).where(
            RegisteredApp.app_key == TOA_APP_KEY, RegisteredApp.status == "active",
            AppMount.tenant_id == membership.tenant_id, AppMount.enabled.is_(True),
        )
    )
    if mount is None:
        raise ApiError(404, "toa.not_mounted", "当前企业未启用 ToA 应用")
    return mount


def _platform_mount_status(db: Session, tenant_id: UUID, app_key: str) -> MountStatus:
    if db.get(Tenant, tenant_id) is None:
        raise ApiError(404, "not_found", "未找到企业工作区")
    app = _registered_app(db, app_key)
    return _platform_status(app, _mount(db, app, tenant_id) if app else None)


@router.get(PLATFORM_TOA_MOUNT)
def platform_mount_status(tenant_id: UUID, _: PlatformAdmin, db: DB) -> MountStatus:
    return _platform_mount_status(db, tenant_id, TOA_APP_KEY)


@router.get(PLATFORM_DEVAUTO_MOUNT)
def platform_devauto_mount_status(tenant_id: UUID, _: PlatformAdmin, db: DB) -> MountStatus:
    return _platform_mount_status(db, tenant_id, DEVAUTO_APP_KEY)


@router.put(PLATFORM_TOA_MOUNT)
def set_platform_mount(
    tenant_id: UUID, payload: ToAMountWrite, user: PlatformAdmin, _: CSRF, db: DB,
) -> MountStatus:
    app, mount, _ = _write_mount(db, tenant_id, payload, user)
    return _platform_status(app, mount)


@router.put(PLATFORM_DEVAUTO_MOUNT)
def set_platform_devauto_mount(
    tenant_id: UUID, payload: MountWrite, user: PlatformAdmin, _: CSRF, db: DB,
) -> MountStatus:
    app, mount, _ = _write_mount(db, tenant_id, payload, user, app_key=DEVAUTO_APP_KEY, name="DevAuto")
    return _platform_status(app, mount)


def _write_mount(
    db: Session, tenant_id: UUID, payload: MountWrite, user: User, *,
    marketplace: MarketplaceMountWrite | None = None, app_key: str = TOA_APP_KEY,
    name: str = "ToA",
) -> tuple[RegisteredApp, AppMount | None, Tenant]:
    action = marketplace.action if marketplace else None
    app = _registered_app(db, app_key, lock=True)
    if app is None and payload.enabled and payload.row_version == 0 and action in (None, "install"):
        # Lock/register the app before taking the tenant lock, as in credential issuance.
        app = _register_app(db, user, app_key, name)
    # Acquire the tenant lock before flushing the platform registration audit.
    with db.no_autoflush:
        tenant = lock_tenant(db, tenant_id)
        if app is None or (app.status != "active" and action != "uninstall"):
            raise ApiError(409, f"{app_key}.app_inactive", f"{name} 应用尚未注册或已下线")
        if payload.enabled and tenant_access_mode(tenant.status, "tenant_admin") != "full":
            raise ApiError(409, f"{app_key}.tenant_not_writable", "当前企业状态无法启用应用")
        mount = _mount(db, app, tenant_id)
    if payload.row_version != (mount.row_version if mount else 0):
        raise ApiError(409, "conflict.stale", "应用状态已变更，请刷新")
    installed = bool(mount and mount.uninstalled_at is None)
    if action == "install" and installed:
        raise ApiError(409, f"{app_key}.already_installed", f"此企业已安装 {name}，请使用已装管理")
    if action and action != "install" and not installed:
        raise ApiError(404, f"{app_key}.not_mounted", f"当前企业未安装 {name} 应用")
    was_enabled = bool(mount and mount.enabled)
    if action == "retry_binding" and not was_enabled:
        raise ApiError(409, "toa.mount_paused", "请先启用 ToA 应用再重试机构绑定")
    details = {"app_id": str(app.id), "app_key": app.app_key}
    if app.release_version:
        details["release_version"] = app.release_version
    if action == "uninstall":
        assert mount is not None
        mount.enabled = False
        mount.clear_binding()
        mount.uninstalled_at = utc_now()
        _commit_mount(db, user, mount, details, ["app_mount.uninstalled"])
        return app, mount, tenant
    binding = None
    if app_key == TOA_APP_KEY and payload.enabled and (mount is None or mount.institution_id is None):
        binding = toa.configured_binding(tenant_id, required=isinstance(payload, ToAMountWrite) and payload.retry_binding)
        if binding and db.scalar(select(AppMount.id).where(
            AppMount.app_id == app.id, AppMount.institution_id == binding.institution_id,
        )) is not None:
            # All binding writes lock the app first.
            raise ApiError(409, "toa.binding_conflict", "无法保存此机构绑定，请联系部署管理员")
    if action == "install" and app_key == TOA_APP_KEY:
        assert binding is not None  # Marketplace install requires a validated deployment binding.
        month = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m")
        # configured_binding has already verified the unrestricted usage query.
        for metric in ("renewal-difference", "upsell-conversion"):
            scope = toa.query_metrics(
                binding.institution_id, binding.service_bearer.get_secret_value(), metric, {"month": month},
            )["scope"]
            if scope.get("team_id") is not None or scope.get("agent_id") is not None:
                raise ApiError(409, "toa.binding_scope_invalid", "ToA 机构授权需要覆盖整个机构")
    if app_key == DEVAUTO_APP_KEY and action in ("install", "enable") and not devauto.is_configured(tenant_id):
        raise ApiError(409, "devauto.binding_unconfigured", "部署侧尚未为此企业绑定 DevAuto 实例")
    if action == "install" and app_key == DEVAUTO_APP_KEY:
        if not portal_service.feature_enabled(db, tenant_id, "app_library"):
            raise ApiError(409, "devauto.portal_disabled", "请先开启目标企业的 AI 应用库")
        try:
            snapshot = devauto.read_overview(tenant_id)
        except devauto.DevAutoUnavailable:
            raise ApiError(503, "devauto.unavailable", "无法读取 DevAuto 租户快照") from None
        if {queue.lane for queue in snapshot.queues} != {"primary", "secondary"}:
            raise ApiError(502, "devauto.metrics_invalid", "DevAuto 快照缺少双线队列指标")
    if was_enabled == payload.enabled and binding is None:
        return app, mount, tenant
    if mount is None:
        mount = AppMount(app_id=app.id, tenant_id=tenant_id, enabled=True, row_version=0)
        db.add(mount)
    if payload.enabled:
        mount.enabled = True
        mount.uninstalled_at = None
        if binding is not None:
            encrypted = model_secrets.encrypt_secret(
                db, binding.service_bearer.get_secret_value(), tenant_id,
            )
            mount.institution_id = binding.institution_id
            mount.bearer_encrypted = encrypted
    else:
        mount.enabled = False
    actions = []
    if was_enabled != payload.enabled:
        actions.append("app_mount.enabled" if payload.enabled else "app_mount.disabled")
    if binding is not None:
        actions.append("toa.binding.updated")
    if action == "install":
        actions.append("app_mount.installed")
    _commit_mount(db, user, mount, details, actions)
    return app, mount, tenant


def _commit_mount(
    db: Session, user: User, mount: AppMount, details: dict[str, str], actions: list[str],
) -> None:
    mount.row_version += 1
    mount.updated_by = user.display_name[:64]
    for action in actions:
        db.add_all([
            AuditEvent(tenant_id=mount.tenant_id, actor_user_id=user.id, action=action, details=details),
            AuditEvent(actor_user_id=user.id, action=action, details={**details, "target_tenant_id": str(mount.tenant_id)}),
        ])
    db.commit()


def _marketplace_status(
    app_key: str, app: RegisteredApp | None, mount: AppMount | None, tenant: Tenant, *, verified: bool = False,
) -> MarketplaceMountStatus:
    status = _platform_status(app, mount)
    configured = app_key != DEVAUTO_APP_KEY or devauto.is_configured(tenant.id)
    installed = bool(mount and mount.uninstalled_at is None)
    if app_key == DEVAUTO_APP_KEY:
        status.bound = installed and configured
    return MarketplaceMountStatus(
        **status.model_dump(),
        installed=installed,
        can_enable=configured and tenant_access_mode(tenant.status, "tenant_admin") == "full",
        release_version=app.release_version if app else None,
        checks=["portal", "binding", "metrics", "configuration"] if verified else [],
    )


def _catalog_entry(app_key: str, app: RegisteredApp | None) -> MarketplaceCatalogEntry:
    name, category = MARKETPLACE_APPS[app_key]
    status = "coming_soon" if app_key == WECHAT_APP_KEY else app.status if app else "unregistered"
    return MarketplaceCatalogEntry(
        app_key=app_key, category=category, name=app.name if app else name,
        description=app.description if app else "", release_version=app.release_version if app else None,
        status=status, availability=status if status in ("coming_soon", "offline") else "installable",
    )


@router.get(MARKETPLACE_PATH)
def marketplace_catalog(_: PlatformAdmin, db: DB) -> list[MarketplaceCatalogEntry]:
    apps = {app.app_key: app for app in db.scalars(select(RegisteredApp).where(
        RegisteredApp.app_key.in_(MARKETPLACE_APPS),
    ))}
    return [_catalog_entry(key, apps.get(key)) for key in MARKETPLACE_APPS]


@router.get(f"{MARKETPLACE_PATH}/{{app_key}}")
def marketplace_detail(app_key: str, _: PlatformAdmin, db: DB) -> MarketplaceCatalogEntry:
    if app_key not in MARKETPLACE_APPS:
        raise ApiError(404, "marketplace.app_not_found", "未找到市场应用")
    return _catalog_entry(app_key, _registered_app(db, app_key))


def _installable_app(app_key: str) -> str:
    if app_key not in MARKETPLACE_APPS:
        raise ApiError(404, "marketplace.app_not_found", "未找到市场应用")
    if app_key == WECHAT_APP_KEY:
        raise ApiError(409, "marketplace.coming_soon", "企微公众号即将上线")
    return MARKETPLACE_APPS[app_key][0]


@router.get(MARKETPLACE_MOUNT)
def marketplace_mount_status(app_key: str, tenant_id: UUID, _: PlatformAdmin, db: DB) -> MarketplaceMountStatus:
    _installable_app(app_key)
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise ApiError(404, "not_found", "未找到企业工作区")
    app = _registered_app(db, app_key)
    return _marketplace_status(app_key, app, _mount(db, app, tenant_id) if app else None, tenant)


@router.post(MARKETPLACE_MOUNT)
def change_marketplace_mount(
    app_key: str, tenant_id: UUID, payload: MarketplaceMountWrite, user: PlatformAdmin, _: CSRF, db: DB,
) -> MarketplaceMountStatus:
    name = _installable_app(app_key)
    if payload.action == "install" and not payload.authorize:
        raise ApiError(422, f"{app_key}.authorization_required", f"请先确认 {name} 应用访问授权")
    enabled = payload.action in ("install", "enable", "retry_binding")
    if app_key == TOA_APP_KEY:
        mount_payload = ToAMountWrite(
            enabled=enabled, retry_binding=payload.action in ("install", "retry_binding"),
            row_version=payload.row_version,
        )
    else:
        if payload.action == "retry_binding":
            raise ApiError(422, "devauto.action_invalid", "DevAuto 运行实例绑定由部署侧管理")
        mount_payload = MountWrite(enabled=enabled, row_version=payload.row_version)
    app, mount, tenant = _write_mount(
        db, tenant_id, mount_payload, user, marketplace=payload, app_key=app_key, name=name,
    )
    return _marketplace_status(app_key, app, mount, tenant, verified=payload.action == "install")


@router.get(f"{MARKETPLACE_MOUNT}/audit")
def marketplace_audit(
    app_key: str, tenant_id: UUID, _: PlatformAdmin, db: DB,
    pagination: Annotated[Pagination, Depends(get_pagination)],
) -> Page[MarketplaceAuditEvent]:
    _installable_app(app_key)
    if db.get(Tenant, tenant_id) is None:
        raise ApiError(404, "not_found", "未找到企业工作区")
    statement = select(
        AuditEvent.id, AuditEvent.action, AuditEvent.created_at, AuditEvent.description,
        User.display_name.label("actor"), AuditEvent.details["release_version"].as_string().label("release_version"),
    ).outerjoin(User, User.id == AuditEvent.actor_user_id).where(
        AuditEvent.tenant_id == tenant_id,
        AuditEvent.action.in_((
            "app_mount.installed", "app_mount.enabled", "app_mount.disabled",
            "app_mount.uninstalled", "toa.binding.updated",
        )),
        AuditEvent.details["app_key"].as_string() == app_key,
    ).order_by(AuditEvent.created_at.desc(), AuditEvent.id)
    total = db.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
    rows = db.execute(statement.limit(pagination.limit).offset(pagination.offset)).mappings()
    return Page(
        items=[MarketplaceAuditEvent.model_validate(row) for row in rows],
        total=total, limit=pagination.limit, offset=pagination.offset,
    )


@router.get(TOA_MOUNT)
def binding_status(response: Response, mount: Annotated[AppMount, Depends(_visible_mount)]) -> ToABindingStatus:
    response.headers["Cache-Control"] = "no-store"
    return ToABindingStatus(institution_id=mount.institution_id, row_version=mount.row_version)


def set_binding(
    payload: ToABindingWrite, response: Response, user: CurrentUser, membership: TenantEditor, _: CSRF, db: DB,
) -> ToABindingStatus:
    _authorize_tenant(db, user, membership)
    app = _registered_app(db, TOA_APP_KEY, lock=True)
    tenant = lock_tenant(db, membership.tenant_id)
    if tenant_access_mode(tenant.status, membership.role) != "full":
        raise ApiError(403, "auth.forbidden", "企业工作区当前无法修改配置")
    mount = _mount(db, app, membership.tenant_id) if app and app.status == "active" else None
    if mount is None or not mount.enabled:
        raise ApiError(404, "toa.not_mounted", "当前企业未启用 ToA 应用")
    check_row_version(mount, payload.row_version, db)
    encrypted = model_secrets.encrypt_secret(db, payload.service_bearer.get_secret_value(), mount.tenant_id)
    mount.institution_id = payload.institution_id
    mount.bearer_encrypted = encrypted
    mount.row_version += 1
    mount.updated_by = user.display_name[:64]
    db.add(AuditEvent(
        tenant_id=mount.tenant_id, actor_user_id=user.id, action="toa.binding.updated",
        details={"app_id": str(mount.app_id), "app_key": TOA_APP_KEY},
    ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        # Report the conflict without identifying any other tenant.
        raise ApiError(409, "toa.binding_conflict", "无法保存此机构绑定，请核对机构 ID") from None
    return binding_status(response, mount)


router.add_api_route(TOA_MOUNT, set_binding, methods=["PUT"], route_class_override=WriteOnlyBindingRoute)


@router.get(f"{TOA_MOUNT}/metrics/{{metric}}")
def metrics(
    metric: ToAMetric,
    response: Response,
    mount: Annotated[AppMount, Depends(_visible_mount)],
    db: DB,
    month: Annotated[Month, Query()],
    end_month: Annotated[Month | None, Query()] = None,
    team_id: Annotated[InstitutionRef | None, Query()] = None,
    agent_id: Annotated[InstitutionRef | None, Query()] = None,
) -> dict:
    if mount.institution_id is None or mount.bearer_encrypted is None:
        raise ApiError(409, "toa.unbound", "当前企业尚未绑定 ToA 机构")
    try:
        bearer = model_secrets.decrypt_secret(db, mount.bearer_encrypted)
    except ValueError:
        raise ApiError(503, "toa.bearer_unavailable", "ToA 凭证不可用，请联系部署管理员") from None
    filters = {
        name: value for name, value in (
            ("month", month), ("end_month", end_month), ("team_id", team_id), ("agent_id", agent_id),
        ) if value is not None
    }
    response.headers["Cache-Control"] = "no-store"
    return toa.query_metrics(mount.institution_id, bearer, metric, filters)

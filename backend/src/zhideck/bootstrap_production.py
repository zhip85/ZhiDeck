"""Idempotently create the first platform administrator (and the fixed tenant of a private deployment) after
production migrations."""

from sqlalchemy import select

from zhideck.config import settings
from zhideck.db import SessionLocal
from zhideck.entitlements import QUOTA_KEYS, create_subscription, ensure_default_plans
from zhideck.models import Membership, Organization, Tenant, User
from zhideck.models.plans import Plan, PlanVersion, TenantSubscription
from zhideck.security import hash_password
from zhideck.tenant_profiles import profile_of


def bootstrap_platform_admin() -> None:
    email = settings.bootstrap_platform_admin_email.strip().lower()
    with SessionLocal.begin() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            db.add(
                User(
                    email=email,
                    display_name=settings.bootstrap_platform_admin_name.strip(),
                    password_hash=hash_password(settings.bootstrap_platform_admin_password),
                    is_platform_admin=True,
                )
            )
        elif not user.is_platform_admin:
            raise RuntimeError(
                "BOOTSTRAP_PLATFORM_ADMIN_EMAIL belongs to an existing non-platform user; "
                "refusing to grant platform administrator privileges automatically"
            )


def bootstrap_single_tenant() -> None:
    """Create the one fixed tenant of a private install (NFR-018, T-124).

    The tenant administrator reuses ``BOOTSTRAP_ADMIN_*``. Subscription entitlements are all switched on and quota
    limits removed: a private deployment has no plan sales, so nothing may be locked or capped.
    """
    if settings.multi_tenant_enabled:
        return

    slug = settings.single_tenant_slug.strip()
    email = settings.bootstrap_admin_email.strip().lower()
    with SessionLocal.begin() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.slug == slug))
        if tenant is None:
            tenant = Tenant(
                name=settings.single_tenant_name.strip() or slug,
                slug=slug,
                plan="enterprise",
                status="active",
            )
            db.add(tenant)
            db.flush()
        else:
            tenant.plan = "enterprise"

        root_organization = db.scalar(
            select(Organization).where(
                Organization.tenant_id == tenant.id,
                Organization.parent_id.is_(None),
            )
        )
        if root_organization is None:
            root_organization = Organization(tenant_id=tenant.id, name=tenant.name)
            db.add(root_organization)
            db.flush()

        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(
                email=email,
                display_name=settings.bootstrap_admin_name,
                password_hash=hash_password(settings.bootstrap_admin_password),
                is_platform_admin=False,
            )
            db.add(user)
            db.flush()

        membership = db.scalar(
            select(Membership).where(
                Membership.tenant_id == tenant.id,
                Membership.user_id == user.id,
            )
        )
        if membership is None:
            db.add(
                Membership(
                    tenant_id=tenant.id,
                    user_id=user.id,
                    organization_id=root_organization.id,
                    role="tenant_admin",
                )
            )
        db.flush()
        db.add(profile_of(db, tenant))

        ensure_default_plans(db)
        subscription = db.scalar(
            select(TenantSubscription).where(
                TenantSubscription.tenant_id == tenant.id,
                TenantSubscription.is_current.is_(True),
            )
        )
        # A private install is always on the enterprise plan with every entitlement on. Entitlements are read from the
        # subscription snapshot, not from ``tenant.plan``, so a tenant that already holds a snapshot of another plan
        # (a standard one from an earlier install, say) gets a fresh enterprise snapshot; the old one stays as history.
        current_plan_code = None
        if subscription is not None:
            version = db.get(PlanVersion, subscription.plan_version_id)
            plan = db.get(Plan, version.plan_id) if version is not None else None
            current_plan_code = plan.code if plan is not None else None
        if subscription is None or current_plan_code != "enterprise":
            subscription = create_subscription(db, tenant)
        # No plan sales in a private install: no quota limits.
        subscription.quotas = {key: None for key in QUOTA_KEYS}
        subscription.overage_policy = {key: "soft" for key in QUOTA_KEYS}
        db.flush()


if __name__ == "__main__":
    bootstrap_platform_admin()
    bootstrap_single_tenant()

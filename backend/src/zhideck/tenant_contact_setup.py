"""Create billing contact duties in the caller's provisioning transaction."""
import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from zhideck.config import settings
from zhideck.mail import send_mail
from zhideck.models import MemberInvitation, Organization
from zhideck.models.tenant_contacts import TenantContact


def transfer_primary_billing_contact(db, profile, user):
    """A billing duty sharing the primary identity follows a verified ownership transfer."""
    from sqlalchemy import or_

    if profile.primary_user_id and profile.primary_user_id != user.id:
        profile.admin_phone = ""

    matches = []
    if profile.primary_user_id:
        matches.append(TenantContact.user_id == profile.primary_user_id)
    if profile.primary_invitation_id:
        matches.append(TenantContact.invitation_id == profile.primary_invitation_id)
    if not matches:
        return
    for contact in db.scalars(select(TenantContact).where(TenantContact.tenant_id == profile.tenant_id,
            TenantContact.duty == "billing", or_(*matches))):
        duplicate = db.scalar(select(TenantContact).where(TenantContact.tenant_id == profile.tenant_id,
            TenantContact.duty == "billing", TenantContact.email == user.email, TenantContact.id != contact.id))
        if duplicate:
            db.delete(contact)
            contact = duplicate
        contact.user_id, contact.invitation_id = user.id, None
        contact.name, contact.email = user.display_name, user.email
        contact.row_version += 1


def initialize_billing_contact(db, tenant, profile, config, actor_id):
    same = config.get("billing_same_primary")
    if same is None:
        return  # Older API clients did not submit contact settings.
    if same:
        db.add(TenantContact(tenant_id=tenant.id, name=config["admin_name"], email=str(config["admin_email"]).lower(),
                            duty="billing", user_id=profile.primary_user_id, invitation_id=profile.primary_invitation_id))
        return
    root = db.scalar(select(Organization).where(Organization.tenant_id == tenant.id, Organization.parent_id.is_(None)))
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(days=7)
    email = str(config["billing_email"]).lower()
    name = config["billing_name"].strip()
    invitation = MemberInvitation(tenant_id=tenant.id, organization_id=root.id, email=email, invitee_name=name,
        role="billing_admin", status="pending", invited_by=actor_id, token_hash=hashlib.sha256(token.encode()).hexdigest(), expires_at=expires)
    db.add(invitation)
    db.flush()
    db.add(TenantContact(tenant_id=tenant.id, email=email, name=name, duty="billing", invitation_id=invitation.id))
    send_mail(db, tenant_id=tenant.id, to=email, template="member_invitation", context={"tenant_name": tenant.name,
        "inviter_name": "BeeWork 平台", "invitation_url": f"{settings.app_origin}/invite?token={token}", "expires_at": expires.strftime("%Y-%m-%d %H:%M UTC")}, locale=config.get("locale", "zh-CN"))

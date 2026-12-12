"""Moving secrets to the current keys (T-120): the background re-encryption, master-key rotation, tenant DEK rotation.

* `kms.reencrypt` finds every secret that is still pre-T-120 ciphertext or sits under a retired data key and encrypts it
  again under its scope's active key. It works in batches, commits after each, can be stopped at any point and started
  again, and a second run over finished data changes nothing.
* `kms.rotate_master` makes the provider's newest master key current and re-wraps every data key (the data itself is not
  touched).
* `kms.rotate_tenant_dek` gives one tenant a new data key; the old secrets follow through `kms.reencrypt`.
"""

import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from zhideck import kms, model_secrets
from zhideck.models import PlatformModel, TenantModelEnvironment
from zhideck.models.app_management import AppMount
from zhideck.models.capabilities import ApiPlugin, McpConnection
from zhideck.models.channels import ChannelInstance
from zhideck.models.flow_connections import FlowConnection
from zhideck.models.kms import DataKey
from zhideck.models.login_policy import UserMfa
from zhideck.models.mail import MailSetting
from zhideck.models.notification_rules import NotificationRule
from zhideck.models.webhooks import WebhookEndpoint
from zhideck.worker.queue import enqueue, job_handler

logger = logging.getLogger(__name__)

BATCH = 200


@dataclass(frozen=True)
class Column:
    model: type
    names: tuple[str, ...]


# Every plain string column that holds a secret. (JSON columns are listed below.)
COLUMNS = (
    Column(PlatformModel, ("encrypted_api_key",)),
    Column(TenantModelEnvironment, ("gateway_key_encrypted",)),
    Column(McpConnection, ("secret_encrypted", "oauth_client_secret_encrypted", "oauth_access_encrypted", "oauth_refresh_encrypted")),
    Column(ApiPlugin, ("secret_encrypted", "oauth_client_secret_encrypted", "oauth_access_encrypted")),
    Column(FlowConnection, ("credential_encrypted",)),
    Column(UserMfa, ("secret_encrypted",)),
    Column(WebhookEndpoint, ("secret_encrypted",)),
    Column(MailSetting, ("password_encrypted",)),
    Column(AppMount, ("bearer_encrypted",)),
)


def _tenant_of(row: Any) -> UUID | None:
    return getattr(row, "tenant_id", None)


def _stale(db: Session, token: str | None, tenant_id: UUID | None) -> bool:
    return bool(token) and model_secrets.needs_reencryption(db, token, tenant_id)


def _batch(db: Session, limit: int) -> int:
    """Re-encrypt up to `limit` secrets. Returns how many were changed."""
    changed = 0
    for spec in COLUMNS:
        statement = select(spec.model)
        if spec.model is AppMount:
            # A binding may be rotated by its tenant or cleared during platform unmount.
            statement = statement.where(AppMount.bearer_encrypted.is_not(None)).order_by(AppMount.id).with_for_update()
        for row in db.scalars(statement):
            for name in spec.names:
                token = getattr(row, name)
                if not _stale(db, token, _tenant_of(row)):
                    continue
                try:
                    setattr(row, name, model_secrets.reencrypt(db, token, _tenant_of(row)))
                except ValueError:
                    logger.error("secret cannot be re-encrypted: table=%s column=%s", spec.model.__tablename__, name)
                    continue
                changed += 1
                if changed >= limit:
                    return changed
    for channel in db.scalars(select(ChannelInstance)):
        updated = dict(channel.secret_config or {})
        for key, token in updated.items():
            if _stale(db, token, channel.tenant_id):
                try:
                    updated[key] = model_secrets.reencrypt(db, token, channel.tenant_id)
                except ValueError:
                    logger.error("secret cannot be re-encrypted: table=channel_instances key=%s", key)
                    continue
                changed += 1
        if updated != (channel.secret_config or {}):
            channel.secret_config = updated
        if changed >= limit:
            return changed
    for rule in db.scalars(select(NotificationRule)):
        token = (rule.recipients or {}).get("url_sealed")
        if _stale(db, token, rule.tenant_id):
            try:
                rule.recipients = {**rule.recipients, "url_sealed": model_secrets.reencrypt(db, token, rule.tenant_id)}
            except ValueError:
                logger.error("secret cannot be re-encrypted: table=notification_rules")
                continue
            changed += 1
            if changed >= limit:
                return changed
    return changed


def pending_count(db: Session) -> int:
    count = 0
    for spec in COLUMNS:
        for row in db.scalars(select(spec.model)):
            count += sum(1 for name in spec.names if _stale(db, getattr(row, name), _tenant_of(row)))
    for channel in db.scalars(select(ChannelInstance)):
        count += sum(1 for token in (channel.secret_config or {}).values() if _stale(db, token, channel.tenant_id))
    for rule in db.scalars(select(NotificationRule)):
        count += int(_stale(db, (rule.recipients or {}).get("url_sealed"), rule.tenant_id))
    return count


def queue_reencrypt(db: Session) -> None:
    enqueue(db, "kms.reencrypt", {}, idempotency_key=f"kms.reencrypt:{uuid4().hex}")


@job_handler("kms.reencrypt")
def reencrypt_job(db: Session, payload: dict[str, Any]) -> None:
    changed = _batch(db, BATCH)
    db.commit()
    logger.info("kms.reencrypt: %d secrets moved to the current keys", changed)
    if changed >= BATCH:  # there may be more: continue in a new job so one run never holds a long transaction
        queue_reencrypt(db)
        db.commit()


def rotate_master(db: Session) -> int:
    """Rotate the provider's master key and re-wrap every data key. Returns how many data keys were re-wrapped."""
    provider = kms.get_provider()
    current = provider.rotate()
    count = 0
    for row in db.scalars(select(DataKey)):
        if provider.version_of(row.wrapped_dek) != current:
            row.wrapped_dek = provider.rewrap(row.wrapped_dek, row.key_ref)
            count += 1
    model_secrets.forget_cached_keys()
    return count


@job_handler("kms.rotate_master")
def rotate_master_job(db: Session, payload: dict[str, Any]) -> None:
    count = rotate_master(db)
    db.commit()
    logger.info("kms.rotate_master: %d data keys re-wrapped", count)


def rotate_tenant_dek(db: Session, tenant_id: UUID | str | None, key_ref: str | None = None) -> DataKey:
    """`key_ref` names a customer-owned key (a Vault Transit key) to wrap the new data key; it is remembered for later rotations."""
    row = model_secrets.new_key(db, model_secrets.scope_of(tenant_id), key_ref)
    queue_reencrypt(db)
    return row


@job_handler("kms.rotate_tenant_dek")
def rotate_tenant_dek_job(db: Session, payload: dict[str, Any]) -> None:
    rotate_tenant_dek(db, payload.get("tenant_id"), payload.get("key_ref"))
    db.commit()

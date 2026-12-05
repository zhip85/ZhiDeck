"""Application credentials: generation and the per-call binding check (T-204/BC-02-A, PLAN 3.5)."""

import secrets
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from beework.api_keys import ALPHABET, LAST_USED_WRITE_INTERVAL, SERVING_STATUSES, hash_key
from beework.errors import ApiError
from beework.models import AuditEvent, Tenant, utc_now
from beework.models.app_registry import AppCredential, RegisteredApp, aware

CREDENTIAL_PREFIX = 'bwa_'


def generate_credential() -> tuple[str, str, str]:
    """``(plaintext, sha256, mask)``: ``bwa_`` plus 32 random alphanumerics (~190 bits, so an unsalted hash is enough)."""
    plaintext = CREDENTIAL_PREFIX + ''.join(secrets.choice(ALPHABET) for _ in range(32))
    return plaintext, hash_key(plaintext), f'{plaintext[:8]}••••{plaintext[-4:]}'


def _reject(db: Session, credential: AppCredential, status_code: int, code: str, detail: str, **extra: str):
    details = {'code': code, 'credential_id': str(credential.id), 'app_id': str(credential.app_id)}
    details.update({key: str(value)[:200] for key, value in extra.items()})
    db.add(AuditEvent(
        tenant_id=credential.tenant_id, action='app_credential.rejected', result='failure', details=details,
    ))
    db.commit()  # the refusal itself is evidence and must survive the error response
    raise ApiError(status_code, code, detail)


def _same_id(presented: str | None, bound: UUID) -> bool:
    try:
        return presented is not None and UUID(presented.strip()) == bound
    except ValueError:
        return False


def authenticate_call(
    db: Session, authorization: str | None, app_id: str | None, tenant_id: str | None, channel_id: str | None,
) -> AppCredential:
    """PLAN 3.5: every call must carry the app, tenant and channel IDs and they must equal the credential's binding.

    Refusals that identify a credential are audited in that credential's tenant; an unknown token has no tenant to audit.
    """
    challenge = {'WWW-Authenticate': 'Bearer'}
    if not authorization or not authorization.lower().startswith('bearer '):
        raise ApiError(401, 'app_credential.missing', '请在 Authorization 头中提供应用凭证', challenge)
    plaintext = authorization[7:].strip()
    credential = db.scalar(select(AppCredential).where(AppCredential.key_hash == hash_key(plaintext))) if plaintext else None
    if credential is None:
        raise ApiError(401, 'app_credential.invalid', '应用凭证无效或已吊销', challenge)
    now = utc_now()
    if credential.revoked_at is not None:
        _reject(db, credential, 401, 'app_credential.invalid', '应用凭证无效或已吊销', reason='revoked')
    if credential.expires_at is not None and aware(credential.expires_at) <= now:
        _reject(db, credential, 401, 'app_credential.expired', '应用凭证已过期')
    app = db.get(RegisteredApp, credential.app_id)
    if app is None or app.status != 'active':
        _reject(db, credential, 403, 'app_credential.app_offline', '应用已下线')
    mismatched = [
        field for field, ok in (
            ('app_id', _same_id(app_id, credential.app_id)),
            ('tenant_id', _same_id(tenant_id, credential.tenant_id)),
            ('channel_id', channel_id is not None and channel_id.strip() == credential.channel_id),
        ) if not ok
    ]
    if mismatched:
        _reject(
            db, credential, 403, 'app_credential.binding_mismatch', '调用所带应用、企业、渠道与凭证绑定不一致',
            fields=','.join(mismatched),
        )
    tenant = db.get(Tenant, credential.tenant_id)
    if tenant is None or tenant.status not in SERVING_STATUSES:
        _reject(db, credential, 403, 'tenant_unavailable', '企业工作区当前不可用')
    if credential.last_used_at is None or now - aware(credential.last_used_at) >= LAST_USED_WRITE_INTERVAL:
        credential.last_used_at = now
        db.commit()
    return credential

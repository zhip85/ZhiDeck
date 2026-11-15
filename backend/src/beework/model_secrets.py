"""Secret fields at rest: envelope encryption (T-120, NFR-008).

Every secret column (model keys, channel credentials, MCP / plugin tokens, webhook and MFA secrets ...) is written as
`bw1.{data_key_id}.{token}`: a Fernet token under the scope's data key (DEK), which is itself stored wrapped by the key
provider (`kms.py`). A scope is a tenant, or "platform" for secrets that belong to no tenant. Ciphertext written before
T-120 (a bare Fernet token under MODEL_CREDENTIALS_SECRET) still decrypts, and `needs_reencryption` flags it for the
background migration (`key_rotation.py`).
"""

import base64
import hashlib
import time
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from beework import kms
from beework.config import settings
from beework.models.kms import DataKey

PREFIX = "bw1."
PLATFORM_SCOPE = "platform"
CACHE_SECONDS = 300
_UNWRAPPED: dict[tuple[str, str], tuple[float, bytes]] = {}


def scope_of(tenant_id: UUID | str | None) -> str:
    return PLATFORM_SCOPE if tenant_id is None else str(tenant_id)


def _fernet(dek: bytes) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(dek))


def _legacy() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(settings.model_credentials_secret.encode("utf-8")).digest()))


def _unwrap(row: DataKey) -> bytes:
    cache_key = (str(row.id), row.wrapped_dek)
    hit = _UNWRAPPED.get(cache_key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    dek = kms.get_provider().decrypt_dek(row.wrapped_dek, row.key_ref)
    _UNWRAPPED[cache_key] = (time.monotonic() + CACHE_SECONDS, dek)
    return dek


def forget_cached_keys() -> None:
    _UNWRAPPED.clear()


def active_key(db: Session, scope: str) -> DataKey:
    row = db.scalar(select(DataKey).where(DataKey.scope == scope, DataKey.status == "active"))
    if row is not None:
        return row
    return new_key(db, scope)


def new_key(db: Session, scope: str, key_ref: str | None = None) -> DataKey:
    """Create the scope's next DEK and make it the active one (the previous active key is retired, not deleted)."""
    previous = db.scalars(select(DataKey).where(DataKey.scope == scope).order_by(DataKey.version.desc())).first()
    if key_ref is None and previous is not None:
        key_ref = previous.key_ref  # a customer-owned key keeps wrapping this scope's later data keys
    for _ in range(2):
        try:
            with db.begin_nested():
                if previous is not None and previous.status == "active":
                    previous.status = "retired"
                row = DataKey(
                    scope=scope, version=(previous.version + 1) if previous else 1, status="active",
                    wrapped_dek=kms.get_provider().encrypt_dek(base64.urlsafe_b64decode(Fernet.generate_key()), key_ref),
                    key_ref=key_ref,
                )
                db.add(row)
                db.flush()
            return row
        except IntegrityError:  # another request created it first: use theirs
            db.expire_all()
            existing = db.scalar(select(DataKey).where(DataKey.scope == scope, DataKey.status == "active"))
            if existing is not None:
                return existing
            previous = db.scalars(select(DataKey).where(DataKey.scope == scope).order_by(DataKey.version.desc())).first()
    raise kms.KmsError("could not create a data key")


def encrypt_secret(db: Session, value: str, tenant_id: UUID | str | None = None) -> str:
    row = active_key(db, scope_of(tenant_id))
    token = _fernet(_unwrap(row)).encrypt(value.encode("utf-8")).decode("ascii")
    return f"{PREFIX}{row.id.hex}.{token}"


def decrypt_secret(db: Session, ciphertext: str) -> str:
    try:
        if not ciphertext.startswith(PREFIX):
            return _legacy().decrypt(ciphertext.encode("ascii")).decode("utf-8")
        key_id, _, token = ciphertext[len(PREFIX):].partition(".")
        row = db.get(DataKey, UUID(key_id))
        if row is None:
            raise ValueError("unknown data key")
        return _fernet(_unwrap(row)).decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeError, ValueError, kms.KmsError):
        # Never say why, and never include the ciphertext or any key material.
        raise ValueError("凭证无法解密，请检查密钥配置（KMS / MODEL_CREDENTIALS_SECRET）") from None


def needs_reencryption(db: Session, ciphertext: str, tenant_id: UUID | str | None = None) -> bool:
    """True for pre-T-120 ciphertext, or ciphertext under a retired data key of its scope."""
    if not ciphertext.startswith(PREFIX):
        return True
    try:
        row = db.get(DataKey, UUID(ciphertext[len(PREFIX):].partition(".")[0]))
    except ValueError:
        return True
    return row is None or row.status != "active"


def reencrypt(db: Session, ciphertext: str, tenant_id: UUID | str | None = None) -> str:
    return encrypt_secret(db, decrypt_secret(db, ciphertext), tenant_id)


def _session_of(owner: object) -> Session:
    db = object_session(owner)
    if db is None:
        raise RuntimeError("the row is not attached to a database session; pass the session explicitly")
    return db


def seal(owner: object, value: str) -> str:
    """Encrypt for a row: the row's own session and tenant (rows without a tenant use the platform key)."""
    return encrypt_secret(_session_of(owner), value, getattr(owner, "tenant_id", None))


def unseal(owner: object, ciphertext: str) -> str:
    return decrypt_secret(_session_of(owner), ciphertext)

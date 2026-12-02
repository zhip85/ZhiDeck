"""Uploaded files, addressed by tenant / domain / id keys only (T-121: the store behind it is `object_store`).

User-supplied names never reach the storage: the key is built from UUIDs, and the local store checks every path to stay
inside the storage root.
"""

import logging
from uuid import UUID

from sqlalchemy import event
from sqlalchemy.orm import Session

from beework.object_store import get_store, tenant_key

logger = logging.getLogger(__name__)


def make_key(tenant_id: UUID, kb_id: UUID, document_id: UUID) -> str:
    return tenant_key(tenant_id, "knowledge", kb_id, document_id)


def save(key: str, data: bytes) -> None:
    get_store().save(key, data)


def read(key: str) -> bytes:
    return get_store().read(key)


def exists(key: str) -> bool:
    return get_store().exists(key)


def delete(key: str) -> None:
    get_store().delete(key)


def delete_after_commit(db: Session, key: str) -> None:
    """Remove the file only once the transaction that drops its row has committed: a rollback must not leave a
    document row whose original is already gone."""
    db.info.setdefault(_PENDING, []).append(key)


_PENDING = "file_store.pending_deletes"


@event.listens_for(Session, "after_commit")
def _delete_committed(session: Session) -> None:
    for key in session.info.pop(_PENDING, []):
        try:
            delete(key)
        except Exception:
            logger.exception("Could not delete object-store file after commit: %s", key)


@event.listens_for(Session, "after_rollback")
def _forget_rolled_back(session: Session) -> None:
    session.info.pop(_PENDING, None)

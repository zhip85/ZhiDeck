"""Operator commands for envelope encryption (T-120). Run inside the api container:

    docker compose exec api python /app/scripts/kms_admin.py status
    docker compose exec api python /app/scripts/kms_admin.py reencrypt            # queue the background migration
    docker compose exec api python /app/scripts/kms_admin.py rotate-master        # after adding the new master key
    docker compose exec api python /app/scripts/kms_admin.py rotate-tenant <tenant-id> [customer-key-name]

Nothing here prints a key, a wrapped key or a secret; see docs/kms-operations.md."""

import sys
from uuid import UUID, uuid4

from sqlalchemy import func, select

import zhideck.main  # noqa: F401  (the modules import each other; load the app first)
from zhideck import key_rotation, kms
from zhideck.config import settings
from zhideck.db import SessionLocal
from zhideck.models.kms import DataKey
from zhideck.worker.queue import enqueue


def main(argv: list[str]) -> int:
    command = argv[1] if len(argv) > 1 else "status"
    with SessionLocal() as db:
        if command == "status":
            provider = kms.get_provider()
            print(f"provider: {settings.kms_provider}  current master key: {provider.current_version()}")
            rows = db.execute(select(DataKey.scope, DataKey.status, func.count()).group_by(DataKey.scope, DataKey.status)).all()
            print(f"data keys: {sum(r[2] for r in rows)} in {len({r[0] for r in rows})} scopes")
            print(f"secrets still on old keys: {key_rotation.pending_count(db)}")
            return 0
        if command == "reencrypt":
            key_rotation.queue_reencrypt(db)
        elif command == "rotate-master":
            enqueue(db, "kms.rotate_master", {}, idempotency_key=f"kms.rotate_master:{uuid4().hex}")
        elif command == "rotate-tenant" and len(argv) > 2:
            payload = {"tenant_id": str(UUID(argv[2])), **({"key_ref": argv[3]} if len(argv) > 3 else {})}
            enqueue(db, "kms.rotate_tenant_dek", payload, idempotency_key=f"kms.rotate_tenant_dek:{uuid4().hex}")
        else:
            print(__doc__)
            return 2
        db.commit()
        print("queued; the Worker will run it")
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

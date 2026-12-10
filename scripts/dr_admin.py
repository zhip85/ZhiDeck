"""Operator commands for disaster recovery (T-122). Run inside the api container after restoring the database:

    docker compose exec api python /app/scripts/dr_admin.py plan [tenant-id]      # look, change nothing
    docker compose exec api python /app/scripts/dr_admin.py rebuild [tenant-id]   # queue what is missing; the Worker does the work

It rebuilds the AI gateway (models, tenant teams and keys) and the knowledge engine (datasets and their documents) from BeeWork's own data.
Safe to run again and against a healthy system. Prints counts only, never keys. See docs/ops/backup-restore.md."""

import json
import sys
from uuid import UUID

import zhideck.main  # noqa: F401  (the modules import each other; load the app first)
from zhideck import recovery
from zhideck.db import SessionLocal


def main(argv: list[str]) -> int:
    command = argv[1] if len(argv) > 1 else ""
    if command not in ("plan", "rebuild"):
        print(__doc__)
        return 2
    tenant = UUID(argv[2]) if len(argv) > 2 else None
    with SessionLocal() as db:
        report = recovery.rebuild_external(db, tenant, dry_run=command == "plan")
    print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
    if report.problems:
        print("some systems could not be checked; fix them and run this again", file=sys.stderr)
        return 1
    print("nothing was changed" if report.dry_run else "queued; the Worker will run it (watch `docker compose logs -f worker`)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

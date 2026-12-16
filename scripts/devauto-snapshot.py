"""Read-only snapshot adapter for the resident two-lane dispatch instance."""

import json
import os
import re
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import UUID

STATES = (("running", "running"), ("queued", "inbox"), ("done", "done"))
TASK_REF = re.compile(r"(\d{1,12}-\d{1,12})-")
CONFIRMATION_ID = re.compile(r"c\d{1,12}")
CONFIRMATION_STATES = {"pending", "approved", "rejected", "executed", "executed_blocked"}
STALE_SECONDS = 120 * 60


def lane_snapshot(root: Path, lane: str, suffix: str, now: datetime) -> tuple[dict, list[dict], int]:
    counts = dict.fromkeys((state for state, _ in STATES), 0)
    tasks = []
    stale = 0
    seen = set()
    # The dispatchers rename a job between directories. Scan in dispatch order
    # and keep at most one observation of a job in a lane during a transition.
    for state, directory in (STATES[1], STATES[0], STATES[2]):
        for path in (root / f"{directory}{suffix}").iterdir():
            if path.suffix != ".job" or path.name in seen:
                continue
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                updated = datetime.fromtimestamp(path.stat().st_mtime, UTC)
            except FileNotFoundError:
                continue
            seen.add(path.name)
            counts[state] += 1
            match = TASK_REF.match(path.stem)
            if match:
                tasks.append({
                    "reference": match[1], "lane": lane, "status": state, "updated_at": updated.isoformat(),
                })
            if state == "running" and (now - updated).total_seconds() >= STALE_SECONDS:
                stale += 1
    return {"lane": lane, **counts}, tasks, stale


def confirmation_snapshot(path: Path) -> tuple[list[dict] | None, int | None]:
    if not path.parent.is_dir():
        raise OSError("Confirmation source directory unavailable")
    if path.is_symlink():
        raise OSError("Invalid confirmation source")
    try:
        with path.open(encoding="utf-8") as source:
            rows = json.load(source)
    except FileNotFoundError:
        return None, None
    if not isinstance(rows, list):
        raise ValueError("Invalid confirmation source")
    items = []
    for row in rows:
        if not CONFIRMATION_ID.fullmatch(row["id"]) or row["status"] not in CONFIRMATION_STATES:
            raise ValueError("Invalid confirmation status")
        items.append({"id": row["id"], "status": row["status"]})
    items.reverse()
    items.sort(key=lambda item: item["status"] != "pending")
    return items[:40], sum(item["status"] == "pending" for item in items)


def snapshot(tenant_id: UUID, primary: Path, secondary: Path, confirmations: Path) -> dict:
    now = datetime.now(UTC)
    first, first_tasks, first_stale = lane_snapshot(primary, "primary", "", now)
    second, second_tasks, second_stale = lane_snapshot(secondary, "secondary", "2", now)
    tasks = sorted(first_tasks + second_tasks, key=lambda task: task["updated_at"], reverse=True)
    tasks.sort(key=lambda task: task["status"] == "done")
    cards, pending = confirmation_snapshot(confirmations)
    return {
        "tenant_id": str(tenant_id), "observed_at": now.isoformat(), "queues": [first, second],
        "tasks": tasks[:40], "confirmations": cards, "confirmation_pending": pending,
        "stale_running": first_stale + second_stale,
    }


def main() -> None:
    tenant_id = UUID(os.environ["DEVAUTO_TENANT_ID"])

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path != "/snapshot":
                self.send_error(404)
                return
            try:
                data = snapshot(tenant_id, Path("/dispatch"), Path("/dispatch2"), Path("/state/confirmations.json"))
            except (OSError, ValueError, TypeError, KeyError):
                self.send_error(503, "Snapshot unavailable")
                return
            body = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("0.0.0.0", 8090), Handler) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()

import json
import time
from uuid import UUID
import beework.main  # noqa: F401 - initialize application
from sqlalchemy import select
from beework.db import SessionLocal
from beework.models import Membership
from beework.models.runtime import Run
from beework.api.runs import create_debug_run
from beework.schemas.runs import CreateRunRequest
from beework.runtime.executor import execute_run
from beework.integrations.langfuse import fetch_observations

with SessionLocal() as db:
    member = db.scalar(
        select(Membership).where(
            Membership.tenant_id == UUID("671de43e-93c1-4d53-a1e8-2a75f3041944"),
            Membership.user_id == UUID("7a787fdb-2ebc-4b23-aa24-2e61751cfebe"),
        )
    )
    response = create_debug_run(
        UUID("fe3fc994-a883-43b7-b0be-f03c0047f386"),
        CreateRunRequest(message="我今天特别生气，你帮我看看我现在是什么情绪"),
        member,
        None,
        db,
    )
    db.commit()
    rid = response.run_id
with SessionLocal() as db:
    execute_run(db, rid)
with SessionLocal() as db:
    run = db.get(Run, rid)
    print(
        json.dumps(
            {
                "run_id": str(rid),
                "status": run.status,
                "route": (run.output or {}).get("route"),
                "trace_url": run.trace_url,
                "error_code": run.error_code,
            },
            ensure_ascii=False,
            default=str,
        )
    )
    if run.trace_url:
        deadline = time.monotonic() + 30
        observations = []
        while not observations and time.monotonic() < deadline:
            observations = fetch_observations(run.trace_url.rsplit("/", 1)[-1])
            if not observations:
                time.sleep(1)
        if not observations:
            raise RuntimeError("Langfuse observations not visible within 30 seconds")
        print(
            json.dumps(
                [
                    {
                        k: o.get(k)
                        for k in (
                            "id",
                            "name",
                            "parentObservationId",
                            "startTime",
                            "endTime",
                            "type",
                        )
                    }
                    for o in observations
                ],
                ensure_ascii=False,
                default=str,
            )
        )

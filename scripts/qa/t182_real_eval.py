"""Re-run the stored task-only route benchmark through the production classifier."""

import json
import beework.main  # noqa: F401 - initialize application modules in supported order
from uuid import UUID
from beework.db import SessionLocal
from beework.models import AuditEvent
from beework.models.assistants import Assistant
from beework.models.evaluations import Evaluation
from beework.evaluations import (
    create_evaluation,
    run_evaluation,
    route_analysis,
    route_evaluation_gate,
)

with SessionLocal() as db:
    original = db.get(Evaluation, UUID("1925f4af-b265-4418-82af-087c677dddee"))
    assistant = db.get(Assistant, original.assistant_id)
    evaluation = create_evaluation(
        db,
        assistant,
        name="T-182 independent real route acceptance",
        target=original.target,
        target_label=original.target_label,
        dataset=original.dataset,
        items=original.items,
        metrics=original.metrics,
        threshold=95,
        judge_model_id=None,
        route_model_id=original.route_model_id,
        user_id=original.created_by,
    )
    db.add(
        AuditEvent(
            tenant_id=original.tenant_id,
            actor_user_id=original.created_by,
            action="evaluation.created",
            details={"evaluation_id": str(evaluation.id)},
        )
    )
    db.commit()
    eid = evaluation.id
    run_evaluation(db, eid)
with SessionLocal() as db:
    e = db.get(Evaluation, eid)
    a = db.get(Assistant, e.assistant_id)
    print(
        json.dumps(
            {
                "evaluation_id": str(eid),
                "status": e.status,
                "overall": e.overall,
                "scores": e.scores,
                "results": e.results,
                "analysis": route_analysis(e.results, target_accuracy=95),
                "gate": route_evaluation_gate(db, a, 95),
            },
            ensure_ascii=False,
            default=str,
            indent=2,
        )
    )

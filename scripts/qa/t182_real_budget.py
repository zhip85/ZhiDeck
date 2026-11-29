"""Measure real gateway classifier calls under normal and controlled CPU load."""

import json
import multiprocessing
import time
from uuid import UUID

import beework.main  # noqa: F401 - supported application initialization order
from beework import intent_service
from beework.db import SessionLocal
from beework.evaluations import default_route_classifier
from beework.models.assistants import Assistant
from beework.models.evaluations import Evaluation
from beework.runtime.dsl import dsl_from_draft
from t182_timing import burn


class ObservedModel:
    def __init__(self, delegate):
        self.delegate = delegate
        self.calls = 0
        self.active = 0

    def invoke(self, messages, config=None):
        self.calls += 1
        self.active += 1
        try:
            return self.delegate.invoke(messages, config=config)
        finally:
            self.active -= 1


def main():
    for workers in (0, 4):
        stop = multiprocessing.Event()
        processes = [
            multiprocessing.Process(target=burn, args=(stop,)) for _ in range(workers)
        ]
        for process in processes:
            process.start()
        try:
            with SessionLocal() as db:
                evaluation = db.get(
                    Evaluation, UUID("3b7893cd-dcd0-4fc7-8ad1-71a75dc93827")
                )
                assistant = db.get(Assistant, evaluation.assistant_id)
                dsl = dsl_from_draft(assistant, db)
                config = intent_service.config_from_dsl(dsl)
                scope = intent_service.load_scope(db, assistant.tenant_id, config)
                query = evaluation.items[0]["input"]
                candidates = intent_service.build_candidates(
                    db,
                    assistant.tenant_id,
                    config,
                    scope,
                    query,
                    dsl.oc.intent.recall_k,
                )
                classifier = default_route_classifier(db, evaluation, dsl)
                observed = ObservedModel(classifier.llm)
                classifier.llm = observed
                started = time.monotonic()
                result = classifier.classify(query, [], candidates)
                print(
                    json.dumps(
                        {
                            "workers": workers,
                            "elapsed": time.monotonic() - started,
                            "attempts": result.attempts,
                            "failure": result.failure,
                            "calls": observed.calls,
                            "active_at_return": observed.active,
                        }
                    ),
                    flush=True,
                )
                deadline = time.monotonic() + 30
                while observed.active and time.monotonic() < deadline:
                    time.sleep(0.1)
                print(
                    json.dumps(
                        {"workers": workers, "active_after_wait": observed.active}
                    ),
                    flush=True,
                )
        finally:
            stop.set()
            for process in processes:
                process.join(3)
                if process.is_alive():
                    process.terminate()


if __name__ == "__main__":
    main()

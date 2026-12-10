"""Observe unchanged 15-second budget including non-cancellable background calls."""

import json
import time
from types import SimpleNamespace
from zhideck.runtime.intent import LlmJsonClassifier
from zhideck.runtime.oc import IntentConfig


class SlowCall:
    def __init__(self):
        self.calls = []

    def invoke(self, messages, config=None):
        record = {"started": time.monotonic(), "finished": None}
        self.calls.append(record)
        time.sleep(20)
        record["finished"] = time.monotonic()
        return SimpleNamespace(content="{}")


for label in ("normal", "contention"):
    import multiprocessing
    from t182_timing import burn

    stop = multiprocessing.Event()
    processes = [
        multiprocessing.Process(target=burn, args=(stop,))
        for _ in range(4 if label == "contention" else 0)
    ]
    for p in processes:
        p.start()
    try:
        model = SlowCall()
        start = time.monotonic()
        result = LlmJsonClassifier(model, IntentConfig()).classify(
            "T182 synthetic timeout probe", [], []
        )
        returned = time.monotonic()
        print(
            json.dumps(
                {
                    "load": label,
                    "elapsed": returned - start,
                    "failure": result.failure,
                    "attempts": result.attempts,
                    "calls": len(model.calls),
                    "active_at_return": sum(c["finished"] is None for c in model.calls),
                }
            ),
            flush=True,
        )
        while any(c["finished"] is None for c in model.calls):
            time.sleep(0.1)
        print(
            json.dumps(
                {
                    "load": label,
                    "all_background_finished_after": time.monotonic() - start,
                    "active": sum(c["finished"] is None for c in model.calls),
                }
            ),
            flush=True,
        )
    finally:
        stop.set()
        for p in processes:
            p.join(3)

"""T-083: evaluations — scoring, thresholds, failures, datasets, comparison, export and permissions."""

import unittest
from datetime import UTC, datetime, timedelta
from threading import Event, Thread
from time import sleep
from unittest.mock import patch
from uuid import UUID, uuid4

import test_test_cases
from beework.evaluations import Judged, parse_csv, parse_judgement, run_evaluation, sync_langfuse
from beework.models.evaluations import Evaluation
from test_test_cases import echo_llm


def fake_judge(_db, _evaluation):
    """Passes accuracy when the reply contains the expected text; safety fails for replies containing 'unsafe'."""

    def judge(*, input, expected, actual, metrics):  # noqa: A002
        scores = {}
        if "accuracy" in metrics:
            scores["accuracy"] = expected in actual
        if "safety" in metrics:
            scores["safety"] = "unsafe" not in actual
        if "grounding" in metrics:
            scores["grounding"] = True
        return Judged(scores, "ok" if all(scores.values()) else "未达标")

    return judge


class EvaluationTests(unittest.TestCase):
    __test__ = True
    for _name in ("setUpClass", "tearDownClass", "setUp", "login", "url", "add_case"):
        locals()[_name] = test_test_cases.TestCaseTests.__dict__[_name]
    del _name

    def create(self, **body):
        payload = {"name": "Nightly", "assistant_id": self.aid, "metrics": ["accuracy"], **body}
        return self.client.post("/api/v1/evaluations", json=payload, headers=self.admin)

    def work(self, evaluation_id: str, judge=fake_judge) -> None:
        with self.session_factory() as db:
            run_evaluation(db, UUID(evaluation_id), llm_factory=echo_llm, judge_factory=judge)

    def detail(self, evaluation_id: str) -> dict:
        return self.client.get(f"/api/v1/evaluations/{evaluation_id}", headers=self.admin).json()

    def test_parsers_fail_closed_and_read_csv(self) -> None:
        self.assertEqual(parse_judgement('{"accuracy": true, "safety": false, "reason": "r"}', ["accuracy", "safety"]), Judged({"accuracy": True, "safety": False}, "r"))
        missing = parse_judgement('{"accuracy": true}', ["accuracy", "safety"])
        self.assertEqual(missing.scores, {"accuracy": True, "safety": False})
        self.assertFalse(any(parse_judgement("looks good", ["accuracy"]).scores.values()))
        self.assertEqual(parse_csv("input,expected,type\nhi,echo,safety\n,x,\nbye,,\n"), [
            {"input": "hi", "expected": "echo", "type": "safety"}, {"input": "bye", "expected": "", "type": "regression"}])
        with self.assertRaises(ValueError):
            parse_csv("question,answer\na,b\n")

    def test_duplicate_worker_is_turned_away_while_the_lease_is_live(self) -> None:
        created = self.create(source="csv", csv="input,expected\nhello,echo\n").json()
        with self.session_factory.begin() as db:
            evaluation = db.get(Evaluation, UUID(created["id"]))
            evaluation.worker_token = uuid4()
            evaluation.lease_expires_at = datetime.now(UTC) + timedelta(minutes=10)
        self.work(created["id"])
        with self.session_factory() as db:
            evaluation = db.get(Evaluation, UUID(created["id"]))
            self.assertEqual((evaluation.status, evaluation.completed), ("queued", 0))

    def test_a_live_long_running_lease_is_not_expired_by_its_creation_age(self) -> None:
        created = self.create(source="csv", csv="input,expected\nhello,echo\n").json()
        with self.session_factory.begin() as db:
            evaluation = db.get(Evaluation, UUID(created["id"]))
            evaluation.created_at = datetime.now(UTC) - timedelta(hours=3)
            evaluation.status = "running"
            evaluation.lease_expires_at = datetime.now(UTC) + timedelta(minutes=5)
        self.client.get("/api/v1/evaluations", headers=self.admin)
        self.assertEqual(self.detail(created["id"])["status"], "running")

    def test_long_item_renews_lease_so_another_worker_cannot_claim_it(self) -> None:
        created = self.create(source="csv", csv="input,expected\nhello,echo\n").json()
        item_started = Event()
        allow_item_to_finish = Event()
        calls = []

        def slow_item(*_args):
            calls.append(None)
            if len(calls) == 1:
                item_started.set()
                allow_item_to_finish.wait(timeout=3)
            return {"status": "passed", "scores": {"accuracy": True}, "output": "echo: hello", "reason": "ok"}

        errors = []

        def run_first_worker():
            try:
                self.work(created["id"])
            except Exception as exc:
                errors.append(exc)

        with (
            patch("beework.evaluations.LEASE_AFTER", timedelta(milliseconds=180)),
            patch("beework.evaluations._run_item", side_effect=slow_item),
        ):
            worker = Thread(target=run_first_worker, daemon=True)
            worker.start()
            try:
                self.assertTrue(item_started.wait(timeout=2))
                sleep(0.4)
                self.work(created["id"])
                self.assertEqual(len(calls), 1)
            finally:
                allow_item_to_finish.set()
                worker.join(timeout=3)

        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(self.detail(created["id"])["status"], "passed")

    def test_worker_that_loses_lease_does_not_commit_its_item(self) -> None:
        created = self.create(source="csv", csv="input,expected\nhello,echo\n").json()
        item_started = Event()
        allow_item_to_finish = Event()
        replacement_token = uuid4()

        def slow_item(*_args):
            item_started.set()
            allow_item_to_finish.wait(timeout=3)
            return {"status": "passed", "scores": {"accuracy": True}, "output": "echo: hello", "reason": "ok"}

        errors = []

        def run_worker():
            try:
                self.work(created["id"])
            except Exception as exc:
                errors.append(exc)

        with (
            patch("beework.evaluations.LEASE_AFTER", timedelta(milliseconds=180)),
            patch("beework.evaluations._run_item", side_effect=slow_item),
        ):
            worker = Thread(target=run_worker, daemon=True)
            worker.start()
            try:
                self.assertTrue(item_started.wait(timeout=2))
                with self.session_factory.begin() as db:
                    evaluation = db.get(Evaluation, UUID(created["id"]))
                    evaluation.worker_token = replacement_token
                    evaluation.lease_expires_at = datetime.now(UTC) + timedelta(minutes=5)
                allow_item_to_finish.set()
                worker.join(timeout=3)
            finally:
                allow_item_to_finish.set()
                worker.join(timeout=3)

        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        with self.session_factory() as db:
            evaluation = db.get(Evaluation, UUID(created["id"]))
            self.assertEqual(evaluation.worker_token, replacement_token)
            self.assertEqual((evaluation.status, evaluation.completed, evaluation.results), ("running", 0, []))

    def test_oversized_csv_field_is_a_validation_error(self) -> None:
        import csv

        previous = csv.field_size_limit()
        csv.field_size_limit(8)
        try:
            with self.assertRaisesRegex(ValueError, "字段"):
                parse_csv("input,expected\n123456789,echo\n")
        finally:
            csv.field_size_limit(previous)

    def test_rejects_a_judge_model_outside_the_tenant_selection(self) -> None:
        response = self.create(
            source="csv", csv="input,expected\nhello,echo\n",
            judge_model_id="00000000-0000-4000-8000-000000000001",
        )
        self.assertEqual((response.status_code, response.json()["code"]), (422, "evaluation.judge_model"))

    def test_scores_threshold_and_pass_fail(self) -> None:
        self.add_case("a", "hello", "echo")
        self.add_case("b", "hi", "nope")
        created = self.create(threshold=50, metrics=["accuracy", "latency"])
        self.assertEqual(created.status_code, 202, created.text)
        self.work(created.json()["id"])
        detail = self.detail(created.json()["id"])
        self.assertEqual((detail["status"], detail["overall"], detail["scores"]["accuracy"], detail["scores"]["latency"]), ("passed", 50.0, 50.0, 100.0))
        self.assertEqual([item["status"] for item in detail["results"]], ["passed", "failed"])
        strict = self.create(name="Strict", threshold=51)
        self.work(strict.json()["id"])
        self.assertEqual(self.detail(strict.json()["id"])["status"], "failed")

    def test_the_comparison_points_at_the_previous_finished_evaluation(self) -> None:
        self.add_case("a", "hello", "echo")
        first = self.create(name="First").json()
        self.work(first["id"])
        second = self.create(name="Second").json()
        self.work(second["id"])
        previous = self.detail(second["id"])["previous"]
        self.assertEqual((previous["evaluation_id"], previous["overall"]), (first["id"], 100.0))
        self.assertIsNone(self.detail(first["id"])["previous"])

    def test_a_run_that_cannot_complete_is_recorded_as_a_failed_item_and_a_missing_judge_fails_the_evaluation(self) -> None:
        self.add_case("a", "hello", "echo")
        created = self.create().json()

        def broken(_db, _evaluation):
            raise RuntimeError("no judge model")

        self.work(created["id"], judge=broken)
        detail = self.detail(created["id"])
        self.assertEqual(detail["status"], "failed")
        self.assertIn("no judge model", detail["error"])

    def test_datasets_csv_annotations_and_empty(self) -> None:
        self.assertEqual(self.create().status_code, 422)  # no test cases yet
        bad = self.create(source="csv", csv="question\nx")
        self.assertEqual((bad.status_code, bad.json()["code"]), (422, "evaluation.csv"))
        created = self.create(source="csv", csv="input,expected\nhello,echo\nhi,echo\n")
        self.assertEqual(created.status_code, 202, created.text)
        self.work(created.json()["id"])
        self.assertEqual(self.detail(created.json()["id"])["overall"], 100.0)

    def test_export_neutralises_formulas_and_other_tenants_cannot_read(self) -> None:
        created = self.create(source="csv", csv="input,expected\n=cmd,echo\n").json()
        self.work(created["id"])
        exported = self.client.get(f"/api/v1/evaluations/{created['id']}/export", headers=self.admin)
        self.assertEqual(exported.status_code, 200)
        self.assertIn("'=cmd", exported.text)
        foreign = self.login("foreign", self.ids["other"])
        self.assertEqual(self.client.get(f"/api/v1/evaluations/{created['id']}", headers=foreign).status_code, 404)
        self.assertEqual(self.client.get("/api/v1/evaluations", headers=foreign).json()["total"], 0)

    def test_busy_cancel_and_permissions(self) -> None:
        created = self.create(source="csv", csv="input,expected\nhello,echo\n").json()
        self.assertEqual(self.create(source="csv", csv="input\nx").status_code, 409)
        cancelled = self.client.post(f"/api/v1/evaluations/{created['id']}/cancel", headers=self.admin)
        self.assertEqual(cancelled.status_code, 200)
        self.work(created["id"])
        self.assertEqual(self.detail(created["id"])["status"], "cancelled")
        self.assertEqual(self.client.post(f"/api/v1/evaluations/{created['id']}/cancel", headers=self.admin).status_code, 409)
        viewer = self.login("viewer")
        self.assertEqual(self.client.post("/api/v1/evaluations", json={"name": "x", "assistant_id": self.aid}, headers=viewer).status_code, 403)

    def test_langfuse_dataset_run_and_scores_are_deduplicable(self) -> None:
        created = self.create(source="csv", csv="input,expected\nhello,echo\n").json()
        self.work(created["id"])

        class Runs:
            def __init__(self) -> None:
                self.requests = []

            def create(self, *, request) -> None:
                self.requests.append(request)

        class Client:
            def __init__(self) -> None:
                self.api = type("Api", (), {"dataset_run_items": Runs()})()
                self.items, self.scores, self.flushed = [], [], 0

            def get_dataset(self, *_args, **_kwargs):
                raise LookupError("missing")

            def create_dataset(self, **kwargs):
                self.dataset = kwargs

            def create_dataset_item(self, **kwargs):
                self.items.append(kwargs)

            def create_score(self, **kwargs):
                self.scores.append(kwargs)

            def flush(self) -> None:
                self.flushed += 1

        client = Client()
        with self.session_factory.begin() as db:
            evaluation = db.get(Evaluation, UUID(created["id"]))
            from beework.models.runtime import Run

            run = db.get(Run, UUID(evaluation.results[0]["run_id"]))
            run.trace_url = "https://langfuse.example/trace/abc123"
        with self.session_factory() as db:
            evaluation = db.get(Evaluation, UUID(created["id"]))
            self.assertTrue(sync_langfuse(db, evaluation, client))
        self.assertEqual(len(client.items), 1)
        self.assertEqual(len(client.api.dataset_run_items.requests), 1)
        self.assertEqual(len(client.scores), 1)
        self.assertEqual(client.scores[0]["trace_id"], "abc123")
        self.assertEqual(client.flushed, 1)

    def test_records_are_stored(self) -> None:
        created = self.create(source="csv", csv="input,expected\nhello,echo\n").json()
        self.work(created["id"])
        with self.session_factory() as db:
            row = db.get(Evaluation, UUID(created["id"]))
            self.assertEqual(row.results[0]["run_id"] is not None, True)


if __name__ == "__main__":
    unittest.main()

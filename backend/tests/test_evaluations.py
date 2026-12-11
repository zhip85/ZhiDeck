"""T-083: evaluations — scoring, thresholds, failures, datasets, comparison, export and permissions."""

import unittest
from datetime import UTC, datetime, timedelta
from threading import Event, Thread
from time import sleep
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy import select

import test_test_cases
from test_test_cases import echo_llm
from zhideck.approvals import ensure_policies
from zhideck.evaluations import (
    Judged,
    _run_route_item,
    parse_csv,
    parse_judgement,
    route_analysis,
    route_evaluation_gate,
    run_evaluation,
    sync_langfuse,
)
from zhideck.models.assistants import Assistant
from zhideck.models.conversations import TenantCompliancePolicy
from zhideck.models.evaluations import Evaluation
from zhideck.runtime.intent import Candidate, ClassifyResult, Scored
from zhideck.runtime.oc import IntentConfig, OCConfig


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
    for _name in ("setUpClass", "tearDownClass", "setUp", "login", "url", "add_case", "approval"):
        locals()[_name] = test_test_cases.TestCaseTests.__dict__[_name]
    del _name

    def create(self, **body):
        payload = {"name": "Nightly", "assistant_id": self.aid, "metrics": ["accuracy"], **body}
        return self.client.post("/api/v1/evaluations", json=payload, headers=self.admin)

    def work(self, evaluation_id: str, judge=fake_judge, route_classifier_factory=None) -> None:
        with self.session_factory() as db:
            run_evaluation(
                db, UUID(evaluation_id), llm_factory=echo_llm, judge_factory=judge,
                route_classifier_factory=route_classifier_factory,
            )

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
            patch("zhideck.evaluations.LEASE_AFTER", timedelta(milliseconds=180)),
            patch("zhideck.evaluations._run_item", side_effect=slow_item),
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
            patch("zhideck.evaluations.LEASE_AFTER", timedelta(milliseconds=180)),
            patch("zhideck.evaluations._run_item", side_effect=slow_item),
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

    def test_langfuse_experiment_and_scores_are_deduplicable(self) -> None:
        created = self.create(source="csv", csv="input,expected\nhello,echo\n").json()
        self.work(created["id"])

        class Dataset:
            def __init__(self) -> None:
                self.items = []
                self.experiments = []

            def run_experiment(self, **kwargs):
                self.experiments.append(kwargs)
                results = []
                for item in self.items:
                    output = kwargs["task"](item=item)
                    scores = kwargs["evaluators"][0](
                        input=item.input,
                        output=output,
                        expected_output=item.expected_output,
                        metadata=item.metadata,
                    )
                    results.append(SimpleNamespace(item=item, output=output, evaluations=scores))
                return SimpleNamespace(item_results=results)

        class Client:
            def __init__(self) -> None:
                self.dataset = Dataset()
                self.datasets_created = []
                self.items_created = []
                self.scores = {}
                self.flushed = 0

            def get_dataset(self, *_args, **_kwargs):
                if not self.datasets_created:
                    raise LookupError("missing")
                return self.dataset

            def create_dataset(self, **kwargs):
                self.datasets_created.append(kwargs)

            def create_dataset_item(self, **kwargs):
                self.items_created.append(kwargs)
                self.dataset.items.append(SimpleNamespace(**kwargs))

            def create_score(self, **kwargs):
                self.scores[kwargs["score_id"]] = kwargs

            def flush(self) -> None:
                self.flushed += 1

        client = Client()
        with self.session_factory.begin() as db:
            evaluation = db.get(Evaluation, UUID(created["id"]))
            from zhideck.models.runtime import Run

            expected_run_id = evaluation.results[0]["run_id"]
            run = db.get(Run, UUID(evaluation.results[0]["run_id"]))
            run.trace_url = "https://langfuse.example/trace/abc123"
        with self.session_factory() as db:
            evaluation = db.get(Evaluation, UUID(created["id"]))
            self.assertTrue(sync_langfuse(db, evaluation, client))
            client.dataset.items[0].metadata.pop("zhideck_run_id")
            client.dataset.items[0].metadata.pop("zhideck_trace_id")
            self.assertTrue(sync_langfuse(db, evaluation, client))
        self.assertEqual(len(client.datasets_created), 1)
        self.assertEqual(len(client.items_created), 1)
        self.assertEqual(len(client.dataset.experiments), 2)
        self.assertEqual(
            client.dataset.experiments[0]["experiment_id"],
            client.dataset.experiments[1]["experiment_id"],
        )
        self.assertEqual(client.dataset.experiments[0]["max_concurrency"], 1)
        self.assertEqual(client.dataset.experiments[0]["metadata"]["evaluation_id"], created["id"])
        experiment_output = client.dataset.experiments[1]["task"](item=client.dataset.items[0])
        self.assertEqual(experiment_output, {
            "output": "echo: hello",
            "zhideck_run_id": expected_run_id,
            "zhideck_trace_id": "abc123",
        })
        experiment_score = client.dataset.experiments[1]["evaluators"][0](
            metadata=client.dataset.items[0].metadata
        )[0]
        self.assertTrue(experiment_score["value"])
        self.assertEqual(experiment_score["metadata"]["zhideck_trace_id"], "abc123")
        self.assertEqual(len(client.scores), 1)
        self.assertEqual(next(iter(client.scores.values()))["trace_id"], "abc123")
        self.assertEqual(client.flushed, 2)

    def test_records_are_stored(self) -> None:
        created = self.create(source="csv", csv="input,expected\nhello,echo\n").json()
        self.work(created["id"])
        with self.session_factory() as db:
            row = db.get(Evaluation, UUID(created["id"]))
            self.assertEqual(row.results[0]["run_id"] is not None, True)

    def test_route_evaluations_use_route_cases_without_running_the_assistant(self) -> None:
        self.add_case("answer", "hello", "echo")
        route_case = self.add_case("route", "who am I", "", expected_route="l3")
        self.assertEqual(route_case["expected_route"], "l3")

        reply_eval = self.create(name="Replies").json()
        self.assertEqual(reply_eval["total"], 1)
        self.work(reply_eval["id"])

        created = self.create(name="Routes", mode="route")
        self.assertEqual(created.status_code, 202, created.text)
        self.assertEqual((created.json()["threshold"], created.json()["mode"], created.json()["metrics"]), (95, "route", ["route_accuracy"]))

        class NoCandidateClassifier:
            def classify(self, *_args):
                raise AssertionError("an empty candidate scope should not call the model")

        with self.session_factory() as db:
            run_evaluation(
                db,
                UUID(created.json()["id"]),
                route_classifier_factory=lambda *_args: NoCandidateClassifier(),
            )
        detail = self.detail(created.json()["id"])
        self.assertEqual((detail["status"], detail["scores"]["route_accuracy"]), ("passed", 100.0))
        self.assertEqual(
            (detail["results"][0]["expected_route"], detail["results"][0]["predicted_route"]),
            ("l3", "l3"),
        )
        self.assertIsNone(detail["results"][0]["run_id"])
        with self.session_factory() as db:
            assistant = db.get(Assistant, UUID(self.aid))
            self.assertEqual(route_evaluation_gate(db, assistant, 95)["level"], "ok")
            assistant.row_version += 1
            db.commit()
        with self.session_factory() as db:
            assistant = db.get(Assistant, UUID(self.aid))
            self.assertEqual(route_evaluation_gate(db, assistant, 95)["level"], "warn")

    def test_route_evaluation_filters_knowledge_bases_and_never_classifies_them(self) -> None:
        from zhideck.intent_service import Scope
        from zhideck.runtime.dsl import dsl_from_draft

        kb = Candidate(id=str(uuid4()), kind="kb", name="Knowledge")
        tool = Candidate(id=str(uuid4()), kind="api_tool", name="Lookup", direct=True)
        seen = []

        class Classifier:
            def classify(self, query, history, candidates):
                seen.append(candidates)
                return ClassifyResult(scored=[Scored(tool.id, 0.99)])

        with self.session_factory() as db:
            assistant = db.get(Assistant, UUID(self.aid))
            dsl = dsl_from_draft(assistant, db)
            dsl.oc.intent.enabled = True
            evaluation = SimpleNamespace(tenant_id=assistant.tenant_id)
            item = {"input": "lookup", "expected_route": tool.id, "expected_route_name": tool.name}
            with patch("zhideck.intent_service.build_candidates", return_value=[kb, tool]):
                result = _run_route_item(db, evaluation, item, dsl, Classifier(), Scope(entries={}))
            self.assertEqual(seen, [[tool]])
            self.assertEqual(result["predicted_route"], tool.id)
            with patch("zhideck.intent_service.build_candidates", return_value=[kb]):
                result = _run_route_item(db, evaluation, {**item, "expected_route": "l3"}, dsl, Classifier(), Scope(entries={}))
            self.assertEqual(result["predicted_route"], "l3")
            self.assertFalse(result["direct_eligible"])
            self.assertEqual(len(seen), 1)

    def test_route_evaluation_uses_real_faq_preflight_before_classifier(self) -> None:
        from zhideck.intent_service import Scope
        from zhideck.models.capability_registry import CapabilityEntry
        from zhideck.runtime.dsl import dsl_from_draft
        from zhideck.runtime.intent import FaqAnswer

        entry = CapabilityEntry(id=uuid4(), tenant_id=self.ids["tenant"], source_id=uuid4(), kind="kb", name="FAQ",
                                description="", intent_description="", intent_examples=[], input_schema={}, writes=False, direct_enabled=False, direct_output=False)
        scope = Scope(entries={str(entry.id): entry})

        class NeverClassify:
            def classify(self, *_args):
                raise AssertionError("FAQ-only scope must never reach the classifier")

        with self.session_factory() as db:
            assistant = db.get(Assistant, UUID(self.aid))
            dsl = dsl_from_draft(assistant, db)
            item = {"input": "q", "expected_route": str(entry.id), "expected_route_name": "FAQ"}
            with patch("zhideck.intent_service.faq_answer", return_value=FaqAnswer("answer", {"score": 0.9})):
                result = _run_route_item(db, SimpleNamespace(tenant_id=assistant.tenant_id), item, dsl, NeverClassify(), scope)
            self.assertEqual(result["predicted_route"], str(entry.id))
            self.assertTrue(result["always_direct"])
            self.assertTrue(all(row["direct_count"] == 1 for row in route_analysis([result])["calibration"]))
            dsl.oc.intent.enabled = True
            with patch("zhideck.intent_service.faq_answer", return_value=None), patch("zhideck.intent_service.build_candidates", return_value=[entry]) as recall:
                # The source entry is a KB candidate only; no engine hit means L3.
                from zhideck.intent_service import candidate_of
                recall.return_value = [candidate_of(entry)]
                missed = _run_route_item(db, SimpleNamespace(tenant_id=assistant.tenant_id), {**item, "expected_route": "l3"}, dsl, NeverClassify(), scope)
            self.assertEqual(missed["predicted_route"], "l3")

    def test_route_evaluation_honors_priority_rules_without_classifying(self) -> None:
        from zhideck.runtime.oc import IntentRule

        candidate = Candidate(id=str(uuid4()), kind="api_tool", name="Lookup", direct=True)
        intent = IntentConfig(enabled=True, priority_rules_enabled=True, rules=[IntentRule(
            id="rule", name="Lookup rule", match_type="keyword", pattern="lookup", target_entry_id=candidate.id,
        )])
        scope = SimpleNamespace(entries={}, callable_by_id=lambda: {candidate.id: candidate})
        classifier = SimpleNamespace(classify=lambda *_: self.fail("priority rules must bypass classification"))
        with patch("zhideck.intent_service.config_from_dsl", return_value={}), patch("zhideck.intent_service.build_candidates", return_value=[candidate]):
            result = _run_route_item(None, SimpleNamespace(tenant_id=self.ids["tenant"]),
                {"input": "lookup", "expected_route": candidate.id, "expected_route_name": candidate.name},
                SimpleNamespace(oc=OCConfig(intent=intent)), classifier, scope)
        self.assertEqual(result["predicted_route"], candidate.id)
        self.assertTrue(result["always_direct"])

    def test_route_evaluation_missing_arguments_go_to_l3_without_invoking_tools(self) -> None:
        from test_runtime import ScriptedChat

        candidate = Candidate(id=str(uuid4()), kind="mcp_tool", name="Lookup", direct=True,
            input_schema={"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]})
        classifier = SimpleNamespace(classify=lambda *_: ClassifyResult(scored=[Scored(candidate.id, .99, "matches the lookup capability")]),
                                     llm=ScriptedChat(chunks=['{}']), callbacks=[])
        with patch("zhideck.intent_service.config_from_dsl", return_value={}), patch("zhideck.intent_service.build_candidates", return_value=[candidate]):
            result = _run_route_item(None, SimpleNamespace(tenant_id=self.ids["tenant"]),
                {"input": "lookup", "expected_route": "l3", "expected_route_name": "L3"},
                SimpleNamespace(oc=OCConfig(intent=IntentConfig(enabled=True))), classifier, SimpleNamespace(entries={}))
        self.assertEqual((result["predicted_route"], result["reason"]), ("l3", "slots_missing"))
        self.assertFalse(result["direct_eligible"])

    def test_route_rewriting_matches_online_and_prevents_false_gate_pass(self) -> None:
        from zhideck.runtime.compiler import RuntimeDeps
        from zhideck.runtime.dsl import dsl_from_draft
        from zhideck.runtime.intent import Slots
        from zhideck.runtime.rewrite import RewriteResult
        from zhideck.runtime.route_stage import IntentRuntime, route_stage

        candidate = Candidate("lookup", "api_tool", "Lookup", direct=True)
        for late in (True, False):
            with self.subTest(only_low_confidence=late):
                with self.session_factory.begin() as db:
                    assistant = db.get(Assistant, UUID(self.aid))
                    assistant.draft_config = {**assistant.draft_config, "oc": {
                        "intent": {"enabled": True, "threshold": 0.8},
                        "rewrite": {"enabled": True, "only_low_confidence": late},
                    }}
                self.add_case(f"route-{late}", "original", "", expected_route="l3")
                created = self.create(mode="route").json()
                queries = []

                def classify(query, *_, queries=queries):
                    queries.append(query)
                    return ClassifyResult(scored=[Scored(candidate.id, 0.95 if query == "normalized" else 0.4)])

                def rewriter(query, history):
                    return RewriteResult("normalized")

                with (patch("zhideck.evaluations._route_rewriter", return_value=rewriter),
                      patch("zhideck.intent_service.build_candidates", return_value=[candidate])):
                    self.work(created["id"], route_classifier_factory=lambda *_: SimpleNamespace(classify=classify))
                detail = self.detail(created["id"])
                self.assertEqual((detail["status"], detail["scores"]["route_accuracy"]), ("failed", 0.0))
                self.assertTrue(all(row["predicted_route"] == candidate.id for row in detail["results"]))
                self.assertTrue(all(row["run_id"] is None for row in detail["results"]))
                self.assertIn("normalized", queries)
                with self.session_factory() as db:
                    assistant = db.get(Assistant, UUID(self.aid))
                    self.assertEqual(route_evaluation_gate(db, assistant, 95)["level"], "warn")
                    dsl = dsl_from_draft(assistant, db)
                # Compare against the production stage, with capability execution explicitly dry-run.
                runtime = IntentRuntime({}, lambda _: [candidate], classify, lambda *_: Slots("ok"),
                                        lambda *_: self.fail("must not invoke"), lambda *_: None, lambda: None)
                deps = RuntimeDeps(None, None, self.ids["tenant"], lambda _: [], routing=runtime, rewrite=rewriter)
                from zhideck.runtime.glossary_stage import glossary_rewrite_stage

                state = {"input": "original", "history": []}
                state.update(glossary_rewrite_stage(dsl, deps)(state))
                online = route_stage(dsl, deps, dry_run=True)(state)
                self.assertEqual(online["route_info"]["path"], "A")
                self.assertEqual(online["route_info"]["target"]["id"], candidate.id)

    def test_decomposed_route_evaluation_does_not_execute_capabilities(self) -> None:
        from zhideck.runtime.rewrite import RewriteResult

        candidate = Candidate("lookup", "api_tool", "Lookup", direct=True)
        dsl = SimpleNamespace(oc=OCConfig.model_validate({
            "intent": {"enabled": True}, "rewrite": {"enabled": True, "only_low_confidence": False},
        }))
        classifier = SimpleNamespace(classify=lambda *_: ClassifyResult(scored=[Scored(candidate.id, 0.99)]))
        with (patch("zhideck.evaluations._route_rewriter", return_value=lambda *_: RewriteResult("one;two", sub_questions=["one", "two"])),
              patch("zhideck.intent_service.config_from_dsl", return_value={}),
              patch("zhideck.intent_service.build_candidates", return_value=[candidate])):
            result = _run_route_item(None, SimpleNamespace(tenant_id=self.ids["tenant"]),
                {"input": "combined", "expected_route": "l3", "expected_route_name": "L3"},
                dsl, classifier, SimpleNamespace(entries={}))
        self.assertEqual((result["predicted_route"], result["reason"]), ("l3", "decomposed"))
        self.assertFalse(result["direct_eligible"])
        self.assertIsNone(result["run_id"])

    def test_route_rewrite_model_unavailable_keeps_original_query(self) -> None:
        from zhideck.evaluations import _route_rewriter
        from zhideck.runtime.dsl import dsl_from_draft

        with self.session_factory() as db:
            dsl = dsl_from_draft(db.get(Assistant, UUID(self.aid)), db)
            with patch("zhideck.runtime.executor.gateway_rewrite_llm_for", side_effect=RuntimeError("unavailable")):
                result = _route_rewriter(db, SimpleNamespace(tenant_id=self.ids["tenant"], assistant_id=self.aid, id=uuid4()), dsl)("original", [])
        self.assertEqual((result.query, result.failure), ("original", "error"))

    def test_pre_fix_route_evaluations_cannot_pass_the_publish_gate(self) -> None:
        self.add_case("route", "hello", "", expected_route="l3")
        evaluation = self.create(mode="route").json()

        class NoCandidates:
            def classify(self, *_args):
                raise AssertionError("empty scope")

        self.work(evaluation["id"], route_classifier_factory=lambda *_: NoCandidates())
        with self.session_factory.begin() as db:
            assistant = db.get(Assistant, UUID(self.aid))
            self.assertEqual(route_evaluation_gate(db, assistant, 95)["level"], "ok")
            row = db.get(Evaluation, UUID(evaluation["id"]))
            row.dataset = {**row.dataset, "route_evaluation_version": 2}
        with self.session_factory() as db:
            self.assertEqual(route_evaluation_gate(db, db.get(Assistant, UUID(self.aid)), 95)["level"], "warn")

    def test_route_calibration_uses_direct_accuracy_and_confusion_counts(self) -> None:
        analysis = route_analysis([
            {
                "expected_route": "a", "expected_route_name": "A", "predicted_route": "a", "predicted_route_name": "A",
                "direct_route": "a", "confidence": 0.9, "second_confidence": 0.1, "direct_eligible": True, "margin": 0.15,
            },
            {
                "expected_route": "b", "expected_route_name": "B", "predicted_route": "a", "predicted_route_name": "A",
                "direct_route": "a", "confidence": 0.8, "second_confidence": 0.2, "direct_eligible": True, "margin": 0.15,
            },
            {
                "expected_route": "l3", "expected_route_name": "L3", "predicted_route": "l3", "predicted_route_name": "L3",
                "confidence": None, "second_confidence": None, "direct_eligible": False, "margin": 0.15,
            },
            {
                "expected_route": "a", "expected_route_name": "A", "predicted_route": "l3", "predicted_route_name": "L3",
                "direct_route": "a", "confidence": 0.65, "second_confidence": 0.2, "direct_eligible": True, "margin": 0.15,
            },
            {
                "expected_route": "l3", "expected_route_name": "L3", "predicted_route": "l3", "predicted_route_name": "L3",
                "direct_route": "a", "confidence": 0.65, "second_confidence": 0.2, "direct_eligible": True, "margin": 0.15,
            },
        ])
        self.assertEqual(analysis["recommended_threshold"], 0.85)
        first = analysis["calibration"][0]
        self.assertEqual((first["direct_count"], first["direct_accuracy"], first["false_direct"]), (4, 50.0, 2))
        at_065 = next(row for row in analysis["calibration"] if row["threshold"] == 0.65)
        self.assertEqual((at_065["direct_count"], at_065["direct_accuracy"], at_065["false_direct"]), (4, 50.0, 2))
        self.assertEqual(analysis["per_route"][0]["precision"], 50.0)
        self.assertEqual(analysis["confidence_distribution"][-1], {"range": "unknown", "count": 1})
        matrix = {row["expected_route"]: row for row in analysis["confusion_matrix"]}
        self.assertEqual(matrix["b"]["predictions"], [{"route": "a", "route_name": "A", "count": 1}])

    def test_route_classifier_predicts_a_direct_capability_without_executing_it(self) -> None:
        candidate = Candidate(id="capability-1", kind="api_tool", name="Lookup", direct=True)

        class Classifier:
            confidence = 0.9

            def classify(self, _query, _history, candidates):
                self.seen_ids = [item.id for item in candidates]
                return ClassifyResult(scored=[Scored("capability-1", self.confidence)], ms=12)

        classifier = Classifier()
        dsl = SimpleNamespace(oc=OCConfig(intent=IntentConfig(enabled=True)))
        evaluation = SimpleNamespace(tenant_id=uuid4())
        with (
            patch("zhideck.evaluations.intent_service.config_from_dsl", return_value={}),
            patch("zhideck.evaluations.intent_service.build_candidates", return_value=[candidate]),
        ):
            result = _run_route_item(
                None,
                evaluation,
                {"input": "look this up", "expected_route": "capability-1", "expected_route_name": "Lookup"},
                dsl,
                classifier,
                SimpleNamespace(),
            )
            classifier.confidence = 0.6
            low_confidence = _run_route_item(
                None,
                evaluation,
                {"input": "look this up", "expected_route": "capability-1", "expected_route_name": "Lookup"},
                dsl,
                classifier,
                SimpleNamespace(),
            )
        self.assertEqual((result["status"], result["predicted_route"], result["confidence"], result["latency_ms"]), ("passed", "capability-1", 0.9, 12))
        self.assertEqual((low_confidence["predicted_route"], low_confidence["direct_route"]), ("l3", "capability-1"))
        self.assertEqual(classifier.seen_ids, ["capability-1"])

    def configure_route_gate(self) -> None:
        with self.session_factory.begin() as db:
            ensure_policies(db, self.ids["tenant"])["publish"].enabled = True
            row = db.scalar(select(TenantCompliancePolicy).where(TenantCompliancePolicy.tenant_id == self.ids["tenant"]))
            if row is None:
                row = TenantCompliancePolicy(tenant_id=self.ids["tenant"])
                db.add(row)
            row.require_route_evaluation_pass = True

    def test_route_publish_gate_blocks_without_a_matching_evaluation(self) -> None:
        self.configure_route_gate()
        pending = self.client.post(self.url("publish"), json={}, headers=self.admin)
        self.assertEqual(pending.status_code, 202, pending.text)
        approval_id = pending.json()["approval_id"]
        checks = {check["kind"]: check for check in self.approval(approval_id)["checks"] if check.get("kind")}
        self.assertEqual(checks["route_evaluation"]["level"], "warn")
        approver = self.login("admin2")
        blocked = self.client.post(f"/api/v1/approvals/{approval_id}/approve", json={}, headers=approver)
        self.assertEqual((blocked.status_code, blocked.json()["code"]), (409, "evaluation.route_gate_failed"))

    def test_route_publish_gate_allows_matching_high_accuracy_evaluation(self) -> None:
        self.configure_route_gate()
        self.add_case("l3", "tell me something", "", expected_route="l3")
        created = self.create(mode="route").json()

        class NoCandidateClassifier:
            def classify(self, *_args):
                raise AssertionError("an empty candidate scope should not call the model")

        self.work(created["id"], route_classifier_factory=lambda *_args: NoCandidateClassifier())
        pending = self.client.post(self.url("publish"), json={}, headers=self.admin)
        self.assertEqual(pending.status_code, 202, pending.text)
        approval_id = pending.json()["approval_id"]
        checks = {check["kind"]: check for check in self.approval(approval_id)["checks"] if check.get("kind")}
        self.assertEqual(checks["route_evaluation"]["level"], "ok")
        approver = self.login("admin2")
        accepted = self.client.post(f"/api/v1/approvals/{approval_id}/approve", json={}, headers=approver)
        self.assertEqual(accepted.status_code, 200, accepted.text)

    def test_route_publish_gate_finds_matching_evaluation_after_newer_reply_evaluations(self) -> None:
        self.configure_route_gate()
        self.add_case("l3", "tell me something", "", expected_route="l3")
        created = self.create(mode="route").json()

        class NoCandidateClassifier:
            def classify(self, *_args):
                raise AssertionError("an empty candidate scope should not call the model")

        self.work(created["id"], route_classifier_factory=lambda *_args: NoCandidateClassifier())
        with self.session_factory.begin() as db:
            route_evaluation = db.get(Evaluation, UUID(created["id"]))
            db.add_all([
                Evaluation(
                    tenant_id=self.ids["tenant"],
                    assistant_id=UUID(self.aid),
                    name=f"Reply {index}",
                    target={"kind": "draft"},
                    target_label="draft",
                    dataset={"source": "test_cases"},
                    items=[],
                    metrics=["accuracy"],
                    threshold=85,
                    status="failed",
                    total=0,
                    completed=0,
                    created_at=route_evaluation.created_at + timedelta(seconds=index + 1),
                )
                for index in range(101)
            ])
        with self.session_factory() as db:
            assistant = db.get(Assistant, UUID(self.aid))
            self.assertEqual(route_evaluation_gate(db, assistant, 95)["level"], "ok")


if __name__ == "__main__":
    unittest.main()

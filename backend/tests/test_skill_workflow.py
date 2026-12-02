"""T-164: step-type Skills — the skill.yaml graph, expressions, parallel execution and the run endpoint."""

import datetime
import io
import json
import shutil
import tempfile
import threading
import unittest
import zipfile
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select

import test_assistants
from beework import skill_package, skill_workflow
from beework.config import settings
from beework.models.capability_registry import CapabilityEntry
from beework.models.tools import ToolInvocation
from beework.tools.executor import ToolContext, invoke_tool
from beework.worker.runner import run_once

SKILL_MD = "---\nname: 退货助手\ndescription: 处理退货与退款问题的步骤\n---\n\n# 退货助手\n\n先确认订单号，再说明退货规则。\n"


def zip_of(files: dict[str, bytes | str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content if isinstance(content, bytes) else content.encode())
    return buffer.getvalue()


def workflow(**overrides: Any) -> skill_workflow.Workflow:
    data = {
        "name": "demo",
        "inputs": {"type": "object", "properties": {}},
        "uses": ["cap:one"],
        "steps": [{"id": "a", "call": "cap:one"}],
    }
    data.update(overrides)
    return skill_workflow.parse_workflow(data)


class ParseTests(unittest.TestCase):
    def test_a_valid_graph_is_normalised(self) -> None:
        parsed = skill_workflow.parse_workflow({
            "name": "demo",
            "inputs": {"type": "object", "required": ["q"], "properties": {"q": {"type": "string"}}},
            "uses": ["cap:one", "cap:two", "cap:one"],
            "steps": [
                {"id": "a", "call": "cap:one", "args": {"q": "{{inputs.q}}"}},
                {"id": "b", "call": "cap:two", "args": {"x": "{{steps.a.output}}"}, "depends_on": ["a"], "on_error": "skip"},
            ],
            "output": "{{steps.b.output}}",
        })
        self.assertEqual(parsed.uses, ("cap:one", "cap:two"))
        self.assertEqual([(s.id, s.call, s.on_error) for s in parsed.steps], [("a", "cap:one", "fail"), ("b", "cap:two", "skip")])
        self.assertEqual(parsed.name, "demo")

    def test_broken_graphs_are_refused(self) -> None:
        cases = {
            "空的 steps": {"steps": []},
            "id 重复": {"steps": [{"id": "a", "call": "cap:one"}, {"id": "a", "call": "cap:one"}]},
            "call 不在 uses": {"steps": [{"id": "a", "call": "cap:other"}]},
            "依赖不存在": {"steps": [{"id": "a", "call": "cap:one", "depends_on": ["z"]}]},
            "依赖成环": {"steps": [{"id": "a", "call": "cap:one", "depends_on": ["b"]}, {"id": "b", "call": "cap:one", "depends_on": ["a"]}]},
            "自我依赖": {"steps": [{"id": "a", "call": "cap:one", "depends_on": ["a"]}]},
            "on_error 非法": {"steps": [{"id": "a", "call": "cap:one", "on_error": "retry-hard"}]},
            "uses 前缀错误": {"uses": ["one"], "steps": [{"id": "a", "call": "one"}]},
        }
        for label, overrides in cases.items():
            with self.subTest(label), self.assertRaises(skill_workflow.WorkflowError):
                workflow(**overrides)

    def test_expressions_are_validated(self) -> None:
        good = ["{{inputs.q}}", "{{inputs.q | default('x')}}", "{{steps.a.output.path.to.value}}", "前缀 {{steps.a.output}} 后缀"]
        for value in good:
            with self.subTest(value):
                workflow(steps=[{"id": "a", "call": "cap:one"}], output=value)
        bad = ["{{secret.q}}", "{{steps.a.x}}", "{{steps.a.output | evil()}}", "{{inputs..q}}", "{{steps.z.output}}"]
        for value in bad:
            with self.subTest(value), self.assertRaises(skill_workflow.WorkflowError):
                workflow(steps=[{"id": "a", "call": "cap:one"}], output=value)

    def test_values_must_be_json_and_acyclic(self) -> None:
        recursive: list[Any] = []
        recursive.append(recursive)
        cases = {
            "日期": {"x": datetime.date(2026, 1, 1)},
            "字节": {"x": b"bytes"},
            "循环引用": {"x": recursive},
            "非字符串键": {1: "value"},
        }
        for label, args in cases.items():
            with self.subTest(label), self.assertRaises(skill_workflow.WorkflowError):
                workflow(steps=[{"id": "a", "call": "cap:one", "args": args}])

    def test_size_limits_are_enforced(self) -> None:
        with self.assertRaises(skill_workflow.WorkflowError):
            workflow(steps=[{"id": f"s{index}", "call": "cap:one"} for index in range(skill_workflow.MAX_STEPS + 1)])
        with self.assertRaises(skill_workflow.WorkflowError):
            workflow(output="{{inputs." + "a" * skill_workflow.MAX_EXPRESSION_CHARS + "}}")
        parsed = workflow(steps=[{"id": "a", "call": "cap:one"}])

        def big(name: str, args: dict[str, Any], step: skill_workflow.Step) -> skill_workflow.StepRun:
            return skill_workflow.StepRun(step.id, "ok", "x" * (skill_workflow.MAX_STEP_OUTPUT_CHARS + 100))

        run = skill_workflow.execute(parsed, {}, {"a": "cap:one"}, big)
        self.assertEqual(len(run.content), skill_workflow.MAX_STEP_OUTPUT_CHARS)

    def test_a_step_reference_must_be_a_direct_dependency(self) -> None:
        with self.assertRaises(skill_workflow.WorkflowError):
            workflow(steps=[
                {"id": "a", "call": "cap:one"},
                {"id": "b", "call": "cap:one", "args": {"x": "{{steps.a.output}}"}},
            ])


class RenderTests(unittest.TestCase):
    def test_whole_templates_keep_their_type_and_strings_are_concatenated(self) -> None:
        inputs = {"q": "hello"}
        outputs = {"a": json.dumps({"n": 5, "deep": {"v": ["x", "y"]}})}
        self.assertEqual(skill_workflow.render("{{inputs.q}}", inputs, outputs), "hello")
        self.assertEqual(skill_workflow.render("{{steps.a.output.n}}", inputs, outputs), 5)
        self.assertEqual(skill_workflow.render("{{steps.a.output.deep.v.1}}", inputs, outputs), "y")
        self.assertEqual(skill_workflow.render("n={{steps.a.output.n}}", inputs, outputs), "n=5")
        self.assertEqual(skill_workflow.render({"k": ["{{inputs.q}}"]}, inputs, outputs), {"k": ["hello"]})
        self.assertEqual(skill_workflow.render("{{steps.a.output.none | default('fallback')}}", inputs, outputs), "fallback")


class ExecuteTests(unittest.TestCase):
    def call_ok(self, name: str, args: dict[str, Any], step: skill_workflow.Step) -> skill_workflow.StepRun:
        return skill_workflow.StepRun(step.id, "ok", json.dumps({"echo": args}))

    def test_independent_steps_run_in_parallel(self) -> None:
        barrier = threading.Barrier(2)

        def call(name: str, args: dict[str, Any], step: skill_workflow.Step) -> skill_workflow.StepRun:
            barrier.wait(timeout=2)  # if the steps ran one after another this would time out
            return skill_workflow.StepRun(step.id, "ok", step.id)

        parsed = workflow(uses=["cap:one"], steps=[
            {"id": "a", "call": "cap:one"},
            {"id": "b", "call": "cap:one"},
        ])
        run = skill_workflow.execute(parsed, {}, {"a": "cap:one", "b": "cap:one"}, call)
        self.assertEqual([s.status for s in run.steps], ["ok", "ok"])

    def test_skip_continues_with_an_empty_output_and_fail_stops(self) -> None:
        def call(name: str, args: dict[str, Any], step: skill_workflow.Step) -> skill_workflow.StepRun:
            if step.id == "a":
                return skill_workflow.StepRun(step.id, "error", "boom", "tool.failed")
            return skill_workflow.StepRun(step.id, "ok", "ok")

        skipped = workflow(steps=[
            {"id": "a", "call": "cap:one", "on_error": "skip"},
            {"id": "b", "call": "cap:one", "depends_on": ["a"]},
        ], output="[{{steps.a.output | default('none')}}:{{steps.b.output}}]")
        run = skill_workflow.execute(skipped, {}, {"a": "cap:one", "b": "cap:one"}, call)
        self.assertEqual(run.content, "[none:ok]")
        self.assertEqual([s.status for s in run.steps], ["skipped", "ok"])

        stopped = workflow(steps=[
            {"id": "a", "call": "cap:one"},
            {"id": "b", "call": "cap:one", "depends_on": ["a"]},
        ])
        with self.assertRaises(skill_workflow.StepFailed) as caught:
            skill_workflow.execute(stopped, {}, {"a": "cap:one", "b": "cap:one"}, call)
        self.assertEqual(caught.exception.step.id, "a")

    def test_a_skipped_last_step_has_an_empty_output_not_the_error_text(self) -> None:
        def call(name: str, args: dict[str, Any], step: skill_workflow.Step) -> skill_workflow.StepRun:
            return skill_workflow.StepRun(step.id, "error", "boom", "tool.failed")

        parsed = workflow(steps=[{"id": "a", "call": "cap:one", "on_error": "skip"}])
        run = skill_workflow.execute(parsed, {}, {"a": "cap:one"}, call)
        self.assertEqual((run.content, run.steps[0].status, run.steps[0].code), ("", "skipped", "tool.failed"))

    def test_the_output_is_rendered_and_references_are_resolved(self) -> None:
        parsed = workflow(
            steps=[{"id": "a", "call": "cap:one", "args": {"q": "{{inputs.q}}"}}],
            output={"answer": "{{steps.a.output.echo.q}}"},
        )
        run = skill_workflow.execute(parsed, {"q": "hi"}, {"a": "cap:one"}, self.call_ok)
        self.assertEqual(json.loads(run.content), {"answer": "hi"})

    def test_retry_reuses_the_registered_executor_policy(self) -> None:
        calls = 0

        def call(name: str, args: dict[str, Any], step: skill_workflow.Step) -> skill_workflow.StepRun:
            nonlocal calls
            calls += 1
            return skill_workflow.StepRun(step.id, "ok", "retried")

        parsed = workflow(steps=[{"id": "a", "call": "cap:one", "on_error": "retry"}])
        run = skill_workflow.execute(parsed, {}, {"a": "cap:one"}, call)
        self.assertEqual((calls, run.steps[0].status), (1, "ok"))

    def test_retry_failure_stops_and_reports_the_failed_step(self) -> None:
        calls = 0

        def call(name: str, args: dict[str, Any], step: skill_workflow.Step) -> skill_workflow.StepRun:
            nonlocal calls
            calls += 1
            return skill_workflow.StepRun(step.id, "error", "still failing", "tool.failed")

        parsed = workflow(steps=[{"id": "a", "call": "cap:one", "on_error": "retry"}])
        with self.assertRaises(skill_workflow.StepFailed) as caught:
            skill_workflow.execute(parsed, {}, {"a": "cap:one"}, call)
        self.assertEqual(caught.exception.step.id, "a")
        self.assertEqual(len(caught.exception.runs), 1)
        self.assertEqual(calls, 1)  # the executor's T-165 policy owns retries, not the DAG

    def test_step_id_length_is_rejected(self) -> None:
        with self.assertRaises(skill_workflow.WorkflowError):
            skill_workflow.parse_workflow(workflow(
                steps=[{"id": "a" * 65, "call": "cap:one"}],
            ).to_dict())

    def test_a_cancelled_or_timed_out_run_stops_before_the_next_step(self) -> None:
        def stop() -> None:
            raise RuntimeError("cancelled")

        with self.assertRaises(RuntimeError):
            skill_workflow.execute(workflow(), {}, {"a": "cap:one"}, self.call_ok, check_stop=stop)


class StepSkillApiTests(test_assistants.AssistantTests):
    def setUp(self) -> None:
        super().setUp()
        self.storage = tempfile.mkdtemp(prefix="beework-workflows-")
        self._storage_setting, settings.file_storage_dir = settings.file_storage_dir, self.storage
        self.addCleanup(lambda: (shutil.rmtree(self.storage, ignore_errors=True), setattr(settings, "file_storage_dir", self._storage_setting)))
        from beework.approvals import ensure_policies

        with self.session_factory.begin() as db:
            ensure_policies(db, UUID(self.ids["tenant"]))["skill"].enabled = False
        self.admin = self.login("admin@example.com")

    def upload(self, data: bytes, filename: str = "SKILL.md", **query):
        params = "&".join(f"{k}={v}" for k, v in {"filename": filename, **query}.items())
        return self.client.post(f"/api/v1/capabilities/skills?{params}", content=data, headers={**self.admin, "Content-Type": "application/octet-stream"})

    def drain(self) -> None:
        run_once("test-worker", self.session_factory, schedule=False)

    def get(self, capability_id: str) -> dict:
        response = self.client.get(f"/api/v1/capabilities/{capability_id}", headers=self.admin)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def ready_instruction_skill(self) -> tuple[str, str]:
        cap = self.upload(SKILL_MD.encode(), name="指南").json()
        self.drain()
        with self.session_factory() as db:
            entry = db.scalar(select(CapabilityEntry).where(CapabilityEntry.source_id == UUID(cap["id"])))
            assert entry is not None
            return cap["id"], str(entry.id)

    def upload_step_skill(self, step_yaml: str, name: str = "步骤助手") -> dict:
        package = zip_of({"SKILL.md": SKILL_MD.replace("退货助手", name), "skill.yaml": step_yaml})
        response = self.upload(package, "pkg.zip", name=name)
        self.assertEqual(response.status_code, 201, response.text)
        self.drain()
        return self.get(response.json()["id"])

    def test_a_step_skill_passes_the_steps_check_and_registers_its_inputs_and_writes(self) -> None:
        _, entry_id = self.ready_instruction_skill()
        yaml = f"""
name: refund-check
description: 核对订单
inputs: {{type: object, required: [order_no], properties: {{order_no: {{type: string}}}}}}
uses: [cap:{entry_id}]
steps:
  - id: guide
    call: cap:{entry_id}
    args: {{resource: SKILL.md}}
output: "{{{{steps.guide.output}}}}"
"""
        detail = self.upload_step_skill(yaml)
        self.assertEqual((detail["status"], detail["skill"]["security_status"]), ("available", "passed"))
        checks = {item["key"]: item["status"] for item in detail["skill"]["checks"]}
        self.assertEqual(checks["steps"], "passed")
        self.assertEqual(detail["skill"]["workflow"]["steps"][0]["id"], "guide")
        self.assertFalse(detail["skill"]["workflow_writes"])
        with self.session_factory() as db:
            entry = db.scalar(select(CapabilityEntry).where(CapabilityEntry.source_id == UUID(detail["id"])))
            assert entry is not None
            self.assertEqual((entry.input_schema["required"], entry.writes), (["order_no"], False))

    def test_a_broken_graph_fails_the_steps_check_and_stays_a_draft(self) -> None:
        _, entry_id = self.ready_instruction_skill()
        yaml = f"""
uses: [cap:{entry_id}]
steps:
  - id: a
    call: cap:{entry_id}
    depends_on: [missing]
"""
        detail = self.upload_step_skill(yaml, name="坏图")
        self.assertEqual((detail["status"], detail["skill"]["security_status"]), ("draft", "failed"))
        steps = next(item for item in detail["skill"]["checks"] if item["key"] == "steps")
        self.assertEqual(steps["status"], "failed")
        self.assertIn("missing", steps["issues"][0]["reason"])

    def test_the_dry_run_returns_each_step_and_the_output(self) -> None:
        _, entry_id = self.ready_instruction_skill()
        yaml = f"""
inputs: {{type: object, properties: {{}}}}
uses: [cap:{entry_id}]
steps:
  - id: guide
    call: cap:{entry_id}
    args: {{resource: SKILL.md}}
output: "{{{{steps.guide.output}}}}"
"""
        detail = self.upload_step_skill(yaml)
        response = self.client.post(f"/api/v1/capabilities/skills/{detail['id']}/run", json={"inputs": {}}, headers=self.admin)
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual((data["ok"], data["status"], [s["id"] for s in data["steps"]]), (True, "ok", ["guide"]))
        self.assertIn("# 退货助手", data["content"])

    def test_a_write_is_confirmed_once_at_the_skill_level(self) -> None:
        with self.session_factory.begin() as db:
            entry = CapabilityEntry(tenant_id=UUID(self.ids["tenant"]), kind="api_tool", source_id=uuid4(), identifier="op", name="op", writes=True)
            db.add(entry)
            db.flush()
            entry_id = str(entry.id)
        yaml = f"""
uses: [cap:{entry_id}]
steps:
  - id: write
    call: cap:{entry_id}
"""
        detail = self.upload_step_skill(yaml, name="写步骤")
        self.assertTrue(detail["skill"]["workflow_writes"])
        first = self.client.post(f"/api/v1/capabilities/skills/{detail['id']}/run", json={"inputs": {}}, headers=self.admin)
        self.assertEqual((first.status_code, first.json()["status"]), (200, "confirmation_required"))
        self.assertIn("write", first.json()["content"])
        self.assertIn("确认", first.json()["content"])
        second = self.client.post(f"/api/v1/capabilities/skills/{detail['id']}/run", json={"inputs": {}, "confirmed": True}, headers=self.admin)
        self.assertEqual((second.status_code, second.json()["status"]), (200, "error"))  # the fake entry cannot be looked up: it really tried

    def test_the_controlled_executor_calls_it_as_a_tool_and_records_each_step(self) -> None:
        _, entry_id = self.ready_instruction_skill()
        yaml = f"""
uses: [cap:{entry_id}]
steps:
  - id: guide
    call: cap:{entry_id}
    args: {{resource: SKILL.md}}
output: "{{{{steps.guide.output}}}}"
"""
        detail = self.upload_step_skill(yaml)
        with self.session_factory() as db:
            ctx = ToolContext(tenant_id=UUID(self.ids["tenant"]), allowed=frozenset({f"skill:{detail['id']}"}))
            result = invoke_tool(db, ctx, f"skill:{detail['id']}", {})
            self.assertEqual(result.status, "ok", result.content)
            self.assertIn("# 退货助手", result.content)
            record = db.scalar(select(ToolInvocation).where(ToolInvocation.step_id == "guide"))
            assert record is not None
            self.assertEqual((record.skill_id, record.source), (UUID(detail["id"]), "skill"))

    def test_non_executable_uses_fail_the_steps_check(self) -> None:
        with self.session_factory.begin() as db:
            entry = CapabilityEntry(tenant_id=UUID(self.ids["tenant"]), kind="kb", source_id=uuid4(), identifier="kb", name="知识库")
            db.add(entry)
            db.flush()
            entry_id = str(entry.id)
        yaml = f"""
uses: [cap:{entry_id}]
steps:
  - id: lookup
    call: cap:{entry_id}
"""
        detail = self.upload_step_skill(yaml, name="知识库步骤")
        self.assertEqual((detail["status"], detail["skill"]["security_status"]), ("draft", "failed"))
        steps = next(item for item in detail["skill"]["checks"] if item["key"] == "steps")
        self.assertEqual(steps["status"], "failed")
        self.assertIn("可执行", steps["issues"][0]["reason"])

    def test_nested_skill_calls_share_one_call_index_sequence(self) -> None:
        _, instruction_entry = self.ready_instruction_skill()
        child_yaml = f"""
uses: [cap:{instruction_entry}]
steps:
  - id: guide
    call: cap:{instruction_entry}
    args: {{resource: SKILL.md}}
"""
        child = self.upload_step_skill(child_yaml, name="子步骤")
        with self.session_factory() as db:
            child_entry = db.scalar(select(CapabilityEntry).where(
                CapabilityEntry.source_id == UUID(child["id"]), CapabilityEntry.kind == "skill",
            ))
            assert child_entry is not None
            child_entry_id = str(child_entry.id)
        parent_yaml = f"""
uses: [cap:{child_entry_id}, cap:{instruction_entry}]
steps:
  - id: child
    call: cap:{child_entry_id}
  - id: guide
    call: cap:{instruction_entry}
    args: {{resource: SKILL.md}}
"""
        parent = self.upload_step_skill(parent_yaml, name="父步骤")
        run_id = uuid4()
        with self.session_factory() as db:
            ctx = ToolContext(
                tenant_id=UUID(self.ids["tenant"]), allowed=frozenset({f"skill:{parent['id']}"}), run_id=run_id,
            )
            result = invoke_tool(db, ctx, f"skill:{parent['id']}", {})
            self.assertEqual(result.status, "ok", result.content)
            indices = list(db.scalars(select(ToolInvocation.call_index).where(ToolInvocation.run_id == run_id)))
        self.assertEqual(len(indices), 4)
        self.assertEqual(len(set(indices)), 4)

    def test_instruction_skills_keep_their_behaviour(self) -> None:
        cap_id, _ = self.ready_instruction_skill()
        detail = self.get(cap_id)
        self.assertIsNone(detail["skill"]["workflow"])
        self.assertFalse(detail["skill"]["workflow_writes"])


class PackageParsingTests(unittest.TestCase):
    def test_skill_yaml_next_to_skill_md_is_read_and_a_broken_one_is_reported(self) -> None:
        files = {
            "SKILL.md": SKILL_MD,
            "skill.yaml": "uses: [cap:one]\nsteps:\n  - {id: a, call: cap:one}\n",
        }
        package = skill_package.load("pkg.zip", zip_of(files))
        self.assertEqual(package.workflow_raw["uses"], ["cap:one"])
        self.assertIsNone(package.workflow_error)
        broken = skill_package.load("pkg.zip", zip_of({"SKILL.md": SKILL_MD, "skill.yaml": "a: [\n"}))
        self.assertIsNotNone(broken.workflow_error)
        self.assertIn("steps", [item["key"] for item in skill_package.pending_checks()])

    def test_the_steps_check_accepts_an_instruction_skill_and_rejects_a_broken_graph(self) -> None:
        plain = skill_package.load("SKILL.md", SKILL_MD.encode())
        self.assertEqual(skill_package.check_steps(plain)[0], "passed")
        broken = skill_package.load("pkg.zip", zip_of({"SKILL.md": SKILL_MD, "skill.yaml": "uses: [cap:one]\nsteps: []\n"}))
        status, issues = skill_package.check_steps(broken)
        self.assertEqual((status, issues[0]["path"]), ("failed", "skill.yaml"))


if __name__ == "__main__":
    unittest.main()

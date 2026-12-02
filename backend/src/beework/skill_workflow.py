"""Step-type Skills (T-164, 演进 PRD 23.4, 7.3).

A Skill package may carry a ``skill.yaml`` next to ``SKILL.md``. Instead of being instructions the model reads, such a Skill
is a small DAG: every step calls one registered capability, steps without a dependency between them run in parallel, and
the result is built from the step outputs. Nothing here executes code: the only things a step may do are call the
capabilities listed in ``uses`` through the controlled tool executor (T-071), so permissions, argument checks, retry policy
(T-165), approvals (T-181) and the audit trail are the same as any other call.

Expressions are intentionally tiny: ``{{inputs.x}}``, ``{{steps.<id>.output.<path>}}``, string concatenation and
``| default('…')``. No functions, no indexing, no code.
"""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from beework.models.capability_registry import CapabilityEntry

MAX_STEPS = 20
MAX_USES = 50
MAX_EXPRESSION_CHARS = 500
MAX_WORKFLOW_BYTES = 256 * 1024
MAX_STEP_OUTPUT_CHARS = 20_000
MAX_YAML_DEPTH = 40
DEFAULT_CONCURRENCY = 4
ON_ERROR = ("fail", "skip", "retry")
REF_PREFIX = "cap:"

TEMPLATE = re.compile(r"\{\{\s*(.*?)\s*\}\}", re.DOTALL)
DEFAULT_CLAUSE = re.compile(r"\s*\|\s*default\(\s*(['\"])(.*?)\1\s*\)\s*$", re.DOTALL)
PATH_TOKEN = re.compile(r"[A-Za-z0-9_-]+")
_MISSING = object()


class WorkflowError(Exception):
    """The ``skill.yaml`` (or a reference it makes) is not usable; ``reason`` is shown to the user."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Step:
    id: str
    call: str
    args: dict[str, Any] = field(default_factory=dict)
    depends_on: tuple[str, ...] = ()
    on_error: str = "fail"


@dataclass(frozen=True)
class Workflow:
    inputs: dict[str, Any]
    uses: tuple[str, ...]
    steps: tuple[Step, ...]
    output: Any = None
    name: str = ""
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputs": self.inputs,
            "uses": list(self.uses),
            "steps": [
                {"id": s.id, "call": s.call, "args": s.args, "depends_on": list(s.depends_on), "on_error": s.on_error}
                for s in self.steps
            ],
            "output": self.output,
        }


@dataclass
class StepRun:
    """What one step did — the state the UI and the final output show."""

    id: str
    status: str  # ok | error | skipped
    content: str = ""
    code: str | None = None
    output: Any = None
    ms: int = 0


@dataclass
class WorkflowRun:
    content: str
    steps: list[StepRun]


class StepFailed(Exception):
    def __init__(self, step: StepRun, runs: list[StepRun] | None = None) -> None:
        super().__init__(step.code or "tool.failed")
        self.step = step
        self.runs = runs or [step]


# ---------------------------------------------------------------------------
# Parsing and validating skill.yaml
# ---------------------------------------------------------------------------


def _json_value(value: Any, seen: set[int], depth: int = 0) -> None:
    """Reject values that cannot be stored as JSON (dates, bytes, aliases that point back into themselves)."""
    if depth > MAX_YAML_DEPTH:
        raise WorkflowError("skill.yaml 嵌套层级过深")
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise WorkflowError("skill.yaml 不能包含 NaN 或 Infinity")
        return
    if isinstance(value, (dict, list)):
        marker = id(value)
        if marker in seen:
            raise WorkflowError("skill.yaml 不能包含循环引用")
        seen.add(marker)
        try:
            if isinstance(value, dict):
                for key, item in value.items():
                    if not isinstance(key, str):
                        raise WorkflowError("skill.yaml 的对象键必须是字符串")
                    _json_value(item, seen, depth + 1)
            else:
                for item in value:
                    _json_value(item, seen, depth + 1)
        finally:
            seen.remove(marker)
        return
    raise WorkflowError(f"skill.yaml 包含无法保存为 JSON 的值：{type(value).__name__}")


def parse_workflow(raw: dict[str, Any]) -> Workflow:
    if not isinstance(raw, dict):
        raise WorkflowError("skill.yaml 必须是一个映射")
    _json_value(raw, set())
    inputs = raw.get("inputs") or {}
    if not isinstance(inputs, dict):
        raise WorkflowError("inputs 必须是 JSON Schema 对象")
    if "type" in inputs and inputs.get("type") != "object":
        raise WorkflowError("inputs.type 必须是 object")
    properties = inputs.get("properties", {})
    if not isinstance(properties, dict):
        raise WorkflowError("inputs.properties 必须是对象")
    if any(not isinstance(key, str) or not isinstance(schema, dict) for key, schema in properties.items()):
        raise WorkflowError("inputs.properties 的每个属性必须是字符串名和对象 Schema")
    required = inputs.get("required", [])
    if not isinstance(required, list) or any(not isinstance(item, str) for item in required):
        raise WorkflowError("inputs.required 必须是字符串列表")
    if any(item not in properties for item in required):
        raise WorkflowError("inputs.required 里的字段必须存在于 properties")

    raw_uses = raw.get("uses") or []
    if not isinstance(raw_uses, list) or not all(isinstance(item, str) for item in raw_uses):
        raise WorkflowError("uses 必须是能力标识的字符串列表")
    if len(raw_uses) > MAX_USES:
        raise WorkflowError(f"uses 不能超过 {MAX_USES} 个")
    uses = tuple(dict.fromkeys(item.strip() for item in raw_uses if item.strip()))
    for item in uses:
        if not item.startswith(REF_PREFIX) or len(item) <= len(REF_PREFIX):
            raise WorkflowError(f"能力标识必须以 {REF_PREFIX} 开头：{item[:120]}")

    raw_steps = raw.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise WorkflowError("steps 必须是非空列表")
    if len(raw_steps) > MAX_STEPS:
        raise WorkflowError(f"步骤不能超过 {MAX_STEPS} 个")

    steps: list[Step] = []
    seen: set[str] = set()
    for item in raw_steps:
        if not isinstance(item, dict):
            raise WorkflowError("每个步骤必须是对象")
        step_id = item.get("id")
        if not isinstance(step_id, str) or not PATH_TOKEN.fullmatch(step_id):
            raise WorkflowError("步骤 id 只能包含字母、数字、下划线与连字符")
        if len(step_id) > 64:
            raise WorkflowError("步骤 id不能超过64个字符")
        if step_id in seen:
            raise WorkflowError(f"步骤 id 重复：{step_id}")
        seen.add(step_id)
        call = item.get("call")
        if not isinstance(call, str) or call.strip() not in uses:
            raise WorkflowError(f"步骤 {step_id} 的 call 必须在 uses 里声明")
        args = item.get("args") or {}
        if not isinstance(args, dict):
            raise WorkflowError(f"步骤 {step_id} 的 args 必须是对象")
        depends = item.get("depends_on") or []
        if not isinstance(depends, list) or not all(isinstance(dep, str) for dep in depends):
            raise WorkflowError(f"步骤 {step_id} 的 depends_on 必须是 id 列表")
        on_error = item.get("on_error") or "fail"
        if on_error not in ON_ERROR:
            raise WorkflowError(f"步骤 {step_id} 的 on_error 只能是 fail / skip / retry")
        steps.append(Step(step_id, call.strip(), args, tuple(dict.fromkeys(depends)), on_error))

    ids = {step.id for step in steps}
    for step in steps:
        for dep in step.depends_on:
            if dep not in ids:
                raise WorkflowError(f"步骤 {step.id} 依赖了不存在的步骤：{dep}")
            if dep == step.id:
                raise WorkflowError(f"步骤 {step.id} 不能依赖自己")
    _layers(steps)  # raises on a cycle

    for step in steps:
        for ref in _step_references(step.args):
            if ref not in step.depends_on:
                raise WorkflowError(f"步骤 {step.id} 引用了步骤 {ref} 的输出，需要在 depends_on 里声明")
    if raw.get("output") is not None:
        _validate_template(raw["output"], ids)

    name = raw.get("name") if isinstance(raw.get("name"), str) else ""
    description = raw.get("description") if isinstance(raw.get("description"), str) else ""
    return Workflow(inputs, uses, tuple(steps), raw.get("output"), name.strip()[:50], description.strip()[:500])


def _layers(steps: list[Step] | tuple[Step, ...]) -> list[list[Step]]:
    """Steps grouped so every layer only depends on earlier layers; raises on a cycle."""
    remaining = {step.id: step for step in steps}
    done: set[str] = set()
    layers: list[list[Step]] = []
    while remaining:
        ready = [step for step in remaining.values() if set(step.depends_on) <= done]
        if not ready:
            raise WorkflowError("步骤依赖存在环")
        ready.sort(key=lambda step: step.id)
        layers.append(ready)
        for step in ready:
            remaining.pop(step.id)
            done.add(step.id)
    return layers


def _expression(expr: str) -> tuple[str, str | None]:
    """Split ``path | default('…')`` into the path and the default literal."""
    match = DEFAULT_CLAUSE.search(expr)
    if match:
        return expr[: match.start()].strip(), match.group(2)
    return expr.strip(), None


def _parse_path(expr: str) -> tuple[str, list[str]]:
    if len(expr) > MAX_EXPRESSION_CHARS:
        raise WorkflowError("表达式过长")
    tokens = expr.split(".")
    if not tokens or any(not PATH_TOKEN.fullmatch(token) for token in tokens):
        raise WorkflowError(f"表达式语法错误：{expr[:120]}")
    if tokens[0] == "inputs":
        return "inputs", tokens[1:]
    if tokens[0] == "steps":
        if len(tokens) < 3 or tokens[2] != "output":
            raise WorkflowError(f"步骤表达式必须是 steps.<id>.output.<路径>：{expr[:120]}")
        return "steps", tokens[1:]
    raise WorkflowError(f"表达式只能引用 inputs 或 steps：{expr[:120]}")


def _validate_template(value: Any, step_ids: set[str]) -> None:
    if isinstance(value, dict):
        for item in value.values():
            _validate_template(item, step_ids)
        return
    if isinstance(value, list):
        for item in value:
            _validate_template(item, step_ids)
        return
    if not isinstance(value, str):
        return
    if "{{" in value or "}}" in value:
        if value.count("{{") != value.count("}}"):
            raise WorkflowError(f"表达式语法错误：{value[:120]}")
    for match in TEMPLATE.finditer(value):
        path, _default = _expression(match.group(1))
        kind, tokens = _parse_path(path)
        if kind == "steps" and tokens[0] not in step_ids:
            raise WorkflowError(f"表达式引用了不存在的步骤：{tokens[0]}")


def _step_references(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for item in value.values():
            found |= _step_references(item)
    elif isinstance(value, list):
        for item in value:
            found |= _step_references(item)
    elif isinstance(value, str):
        for match in TEMPLATE.finditer(value):
            path, _default = _expression(match.group(1))
            kind, tokens = _parse_path(path)
            if kind == "steps":
                found.add(tokens[0])
    return found


# ---------------------------------------------------------------------------
# Expressions
# ---------------------------------------------------------------------------


def _maybe_json(value: Any) -> Any:
    if isinstance(value, str):
        text = value.strip()
        if text[:1] in ("{", "["):
            try:
                return json.loads(text)
            except ValueError:
                return value
    return value


def _walk(value: Any, tokens: list[str]) -> Any:
    for token in tokens:
        if isinstance(value, dict) and token in value:
            value = value[token]
        elif isinstance(value, list) and token.isdigit() and int(token) < len(value):
            value = value[int(token)]
        else:
            return _MISSING
    return value


def _evaluate(expr: str, inputs: dict[str, Any], outputs: dict[str, Any]) -> Any:
    path, default = _expression(expr)
    kind, tokens = _parse_path(path)
    if kind == "inputs":
        value = _walk(inputs, tokens)
    else:
        value = _maybe_json(outputs.get(tokens[0]))
        value = _walk(value, tokens[2:]) if value is not _MISSING else _MISSING
    if value is _MISSING or value is None:
        return default
    return value


def render(value: Any, inputs: dict[str, Any], outputs: dict[str, Any]) -> Any:
    """Fill the ``{{…}}`` templates in a step's arguments / the workflow's output."""
    if isinstance(value, dict):
        return {key: render(item, inputs, outputs) for key, item in value.items()}
    if isinstance(value, list):
        return [render(item, inputs, outputs) for item in value]
    if not isinstance(value, str):
        return value
    matches = list(TEMPLATE.finditer(value))
    if not matches:
        return value
    if len(matches) == 1 and matches[0].span() == (0, len(value)):
        return _evaluate(matches[0].group(1), inputs, outputs)
    return TEMPLATE.sub(lambda match: _stringify(_evaluate(match.group(1), inputs, outputs)), value)


def _stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def _content_of(value: Any) -> str:
    if value is None:
        return ""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text[:MAX_STEP_OUTPUT_CHARS]


# ---------------------------------------------------------------------------
# Registered capabilities that a workflow refers to
# ---------------------------------------------------------------------------


def tool_name_for(entry: CapabilityEntry) -> str:
    if entry.kind in ("mcp_tool", "api_tool"):
        return f"{entry.kind.split('_')[0]}:{entry.source_id}:{entry.identifier}"
    if entry.kind == "skill":
        return f"skill:{entry.source_id}"
    if entry.kind in ("dify_chatflow", "dify_workflow"):
        return f"connection:{entry.source_id}"
    if entry.kind == "agent":
        return f"agent:{entry.source_id}"
    return ""


def _entries(db: Session, tenant_id: UUID) -> list[CapabilityEntry]:
    return list(db.scalars(
        select(CapabilityEntry).where(
            CapabilityEntry.tenant_id == tenant_id, CapabilityEntry.removed_at.is_(None),
        )
    ))


def _match(rows: list[CapabilityEntry], ref: str) -> CapabilityEntry:
    if not isinstance(ref, str) or not ref.startswith(REF_PREFIX):
        raise WorkflowError(f"能力标识必须以 {REF_PREFIX} 开头：{ref[:120]}")
    token = ref[len(REF_PREFIX):].strip()
    if not token:
        raise WorkflowError("能力标识为空")
    try:
        entry_id = UUID(token)
    except ValueError:
        entry_id = None
    if entry_id is not None:
        matches = [row for row in rows if row.id == entry_id]
    elif "/" in token:
        source, _, identifier = token.rpartition("/")
        matches = [
            row for row in rows
            if row.identifier == identifier and (row.name == source or (row.meta or {}).get("source_name") == source)
        ]
    else:
        matches = [row for row in rows if row.name == token or row.identifier == token]
    if not matches:
        raise WorkflowError(f"未找到能力：{ref[:160]}")
    if len(matches) > 1:
        raise WorkflowError(f"能力引用不唯一：{ref[:160]}")
    return matches[0]


def resolve_ref(db: Session, tenant_id: UUID, ref: str) -> CapabilityEntry:
    """The tenant's registry entry a ``cap:…`` identifier points at. The id (or the source name + tool name) is stable."""
    return _match(_entries(db, tenant_id), ref)


def resolve_refs(db: Session, tenant_id: UUID, refs: tuple[str, ...] | list[str]) -> dict[str, CapabilityEntry]:
    rows = _entries(db, tenant_id)
    return {ref: _match(rows, ref) for ref in refs}


def referenced_writes(db: Session, tenant_id: UUID, uses: tuple[str, ...] | list[str], *, strict: bool = False) -> bool:
    """Whether any referenced capability writes. Unknown/unresolved references are conservative: treated as a write."""
    rows = _entries(db, tenant_id)

    def inspect(ref: str, stack: frozenset[str] = frozenset()) -> bool:
        if ref in stack:  # a reference cycle is conservative: treat it as a write
            return True
        try:
            entry = _match(rows, ref)
        except WorkflowError:
            if strict:
                raise
            return True
        if bool(entry.writes):
            return True
        if entry.kind == "skill":
            from beework.models.capabilities import Skill

            skill = db.get(Skill, entry.source_id)
            if skill is not None and skill.workflow:
                try:
                    nested = parse_workflow(skill.workflow)
                except WorkflowError:
                    if strict:
                        raise
                    return True
                return any(inspect(nested_ref, stack | {ref}) for nested_ref in nested.uses)
        return False

    return any(inspect(ref) for ref in uses)


def check(db: Session, tenant_id: UUID, raw: dict[str, Any] | None) -> tuple[str, list[dict], Workflow | None, bool]:
    """The “步骤编排” check: schema, DAG, expressions and references to this tenant's registry. Instruction-type Skills pass."""
    if raw is None:
        return "passed", [], None, False
    try:
        workflow = parse_workflow(raw)
    except WorkflowError as exc:
        return "failed", [{"path": "skill.yaml", "reason": exc.reason}], None, False
    try:
        entries = resolve_refs(db, tenant_id, workflow.uses)
    except WorkflowError as exc:
        return "failed", [{"path": "skill.yaml", "reason": exc.reason}], workflow, False
    not_executable = [f"{ref}（{entry.kind}）" for ref, entry in entries.items() if not tool_name_for(entry)]
    if not_executable:
        return "failed", [{"path": "skill.yaml", "reason": "uses 只能引用可执行能力：" + "、".join(not_executable)}], workflow, False
    try:
        writes = referenced_writes(db, tenant_id, workflow.uses, strict=True)
    except WorkflowError as exc:
        return "failed", [{"path": "skill.yaml", "reason": exc.reason}], workflow, False
    return "passed", [], workflow, writes


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


def execute(
    workflow: Workflow,
    inputs: dict[str, Any],
    tool_names: dict[str, str],
    call: Callable[[str, dict[str, Any], Step], StepRun],
    *,
    concurrency: int = DEFAULT_CONCURRENCY,
    span_for: Callable[[Step], AbstractContextManager] | None = None,
    check_stop: Callable[[], None] = lambda: None,
    deadline: float | None = None,
) -> WorkflowRun:
    """Run the DAG: every dependency-ready step starts immediately, including in a running parallel batch."""
    outputs: dict[str, Any] = {}
    runs: dict[str, StepRun] = {}

    def invoke(step: Step, snapshot: dict[str, Any]) -> StepRun:
        check_stop()
        args = render(step.args, inputs, snapshot)
        context = span_for(step) if span_for is not None else nullcontext()
        started = time.monotonic()
        with context:
            check_stop()
            if deadline is not None and deadline <= time.monotonic():
                raise TimeoutError("步骤执行超时")
            try:
                outcome = call(tool_names[step.id], args, step)
            except Exception as exc:  # noqa: BLE001 — a provider bug becomes a step failure, never a crash of the run
                outcome = StepRun(step.id, "error", str(getattr(exc, "message", "") or exc)[:300], getattr(exc, "code", "tool.failed"))
        outcome.id = step.id
        outcome.ms = outcome.ms or int((time.monotonic() - started) * 1000)
        return outcome

    remaining = {step.id: step for step in workflow.steps}
    completed: set[str] = set()
    submitted: set[str] = set()
    with ThreadPoolExecutor(max_workers=max(1, min(concurrency, len(workflow.steps) or 1))) as pool:
        futures: dict[Any, Step] = {}

        def submit_ready() -> None:
            snapshot = dict(outputs)
            ready = [
                step for step in remaining.values()
                if step.id not in submitted and set(step.depends_on) <= completed
            ]
            ready.sort(key=lambda step: step.id)
            for step in ready[:concurrency]:
                submitted.add(step.id)
                future = pool.submit(invoke, step, snapshot)
                futures[future] = step

        submit_ready()
        while futures:
            check_stop()
            remaining_budget = None if deadline is None else max(0.0, deadline - time.monotonic())
            if remaining_budget is not None and remaining_budget <= 0:
                for future in futures:
                    future.cancel()
                pool.shutdown(wait=False, cancel_futures=True)
                raise TimeoutError("步骤执行超时")
            done, _ = wait(futures, timeout=remaining_budget, return_when=FIRST_COMPLETED)
            if not done:
                check_stop()
                continue
            for future in done:
                step = futures.pop(future)
                try:
                    outcome = future.result()
                except Exception as exc:  # noqa: BLE001
                    outcome = StepRun(step.id, "error", str(exc)[:300], getattr(exc, "code", "tool.failed"))
                outcome.id = step.id
                outcome.ms = outcome.ms or 0
                runs[step.id] = outcome
                remaining.pop(step.id)
                completed.add(step.id)
                if outcome.status == "ok":
                    outputs[step.id] = outcome.output if outcome.output is not None else _maybe_json(outcome.content)
                elif step.on_error == "skip":
                    outcome.status, outcome.content = "skipped", ""
                    outputs[step.id] = None
                else:
                    ordered_runs = [runs[s.id] for s in workflow.steps if s.id in runs]
                    for other in futures:
                        other.cancel()
                    pool.shutdown(wait=False, cancel_futures=True)
                    raise StepFailed(outcome, ordered_runs)
            submit_ready()

    if workflow.output is not None:
        content = _content_of(render(workflow.output, inputs, outputs))
    elif workflow.steps:
        last = runs[workflow.steps[-1].id]
        content = _content_of(outputs.get(last.id)) if last.status == "ok" else ""
    else:
        content = ""
    return WorkflowRun(content, [runs[step.id] for step in workflow.steps])

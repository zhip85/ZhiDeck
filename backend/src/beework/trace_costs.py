"""Tenant-scoped route costs from billed gateway facts and actual tool invocations (T-168).

L3 planning costs belong to the path, not to every tool it happened to call. Only explicitly
attributed model requests count against a path-B capability. Historical unlinked facts are
not estimated from today's catalog prices.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from beework.intent_service import tool_name_for
from beework.models.capability_registry import CapabilityEntry
from beework.models.tools import ToolInvocation
from beework.models.usage import UsageFact
from beework.schemas.traces import PathCost


@dataclass
class _Cost:
    name: str
    runs: dict[UUID, int | None] = field(default_factory=dict)
    tokens_in: int = 0
    tokens_out: int = 0
    calls: int = 0
    points: Decimal = Decimal(0)
    metered: bool = False

    def response(self, key: str) -> PathCost:
        latencies = [ms for ms in self.runs.values() if ms is not None]
        return PathCost(
            key=key, name=self.name, runs=len(self.runs), tokens_in=self.tokens_in, tokens_out=self.tokens_out,
            tool_calls=self.calls, avg_latency_ms=int(sum(latencies) / len(latencies)) if latencies else None,
            points=self.points if self.metered else None,
        )


def route_costs(db: Session, tenant_id: UUID, rows: list) -> tuple[list[PathCost], list[PathCost], Decimal | None]:
    """Rows are the already-authorized, bounded run selection: id, route, tokens, latency, environment."""
    run_ids = [row[0] for row in rows]
    if not run_ids:
        return [], [], None
    calls = defaultdict(list)
    for call in db.scalars(select(ToolInvocation).where(
        ToolInvocation.tenant_id == tenant_id, ToolInvocation.run_id.in_(run_ids),
    )):
        calls[call.run_id].append(call)
    facts = defaultdict(list)
    environments = {row[0]: row[5] for row in rows}
    for fact in db.scalars(select(UsageFact).where(UsageFact.tenant_id == tenant_id, UsageFact.run_id.in_(run_ids))):
        if fact.environment == environments[fact.run_id]:
            facts[fact.run_id].append(fact)
    entries = list(db.scalars(select(CapabilityEntry).where(CapabilityEntry.tenant_id == tenant_id)))
    by_id = {str(entry.id): entry for entry in entries}
    names = {tool_name_for(entry): entry.name for entry in entries if tool_name_for(entry)}
    paths: dict[str, _Cost] = {}
    capabilities: dict[str, _Cost] = {}
    unassigned = Decimal(0)
    metered = False

    for run_id, route, tokens_in, tokens_out, latency, _environment in rows:
        path = route["path"]
        # Even FAQ replies can have billable guardrail/preprocessing calls. No facts is unknown, not zero.
        has_usage = bool(facts[run_id])
        path_cost = paths.setdefault(path, _Cost(path))
        path_cost.runs[run_id] = latency
        path_cost.tokens_in += sum(f.tokens_in or 0 for f in facts[run_id]) if facts[run_id] else tokens_in or 0
        path_cost.tokens_out += sum(f.tokens_out or 0 for f in facts[run_id]) if facts[run_id] else tokens_out or 0
        path_cost.calls += len(calls[run_id])
        path_cost.metered |= has_usage
        metered |= path_cost.metered
        target = route.get("target") if isinstance(route.get("target"), dict) else {}
        direct_key = None
        if path == "A" and target:
            entry = by_id.get(str(target.get("id")))
            direct_key = (tool_name_for(entry) if entry else "") or f"entry:{target.get('id') or run_id}"
            bucket = capabilities.setdefault(direct_key, _Cost(str(target.get("name") or direct_key)))
            bucket.runs[run_id] = latency
            bucket.metered |= has_usage
            if not facts[run_id]:
                bucket.tokens_in += tokens_in or 0
                bucket.tokens_out += tokens_out or 0
        for call in calls[run_id]:
            bucket = capabilities.setdefault(call.tool_name, _Cost(names.get(call.tool_name, call.tool_name)))
            bucket.runs[run_id] = latency
            bucket.calls += 1
            bucket.metered |= bool(facts[run_id])
        called = {call.tool_name for call in calls[run_id]}
        for fact in facts[run_id]:
            path_cost.points += fact.points
            key = fact.tool_name if fact.tool_name in called else direct_key if not fact.tool_name else None
            if key is None:
                unassigned += fact.points
                continue
            bucket = capabilities[key]
            bucket.points += fact.points
            bucket.tokens_in += fact.tokens_in or 0
            bucket.tokens_out += fact.tokens_out or 0
            bucket.metered = True

    def responses(buckets: dict[str, _Cost]) -> list[PathCost]:
        return sorted((value.response(key) for key, value in buckets.items()), key=lambda row: (-row.runs, row.name or row.key, row.key))

    return responses(paths), responses(capabilities)[:20], unassigned if metered else None

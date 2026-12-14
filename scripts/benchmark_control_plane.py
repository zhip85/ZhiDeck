#!/usr/bin/env python3
"""Measure authenticated console routes through ASGI on synthetic PostgreSQL data."""

import argparse
import json
import math
import re
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import event, select, text

from zhideck.db import SessionLocal, engine
from zhideck.main import app
from zhideck.models import Membership, Organization, Tenant, User
from zhideck.models.assistants import Assistant
from zhideck.models.conversations import EndUser
from zhideck.models.dashboard import DailyAssistantActiveUser, DailyAssistantStat
from zhideck.security import hash_password

EMAIL = "baseline@example.com"
PASSWORD = "Local synthetic benchmark only"
DAYS = 365
ASSISTANTS = 40
ACTIVE_ASSISTANTS = 12
END = date(2026, 3, 1)
START = END - timedelta(days=DAYS - 1)
ROUTES = {
    "assistant-list": ("/api/v1/assistants", {"limit": 20}),
    "dashboard-overview": (
        "/api/v1/dashboard/overview", {"start_date": START, "end_date": END},
    ),
    "dashboard-report": (
        "/api/v1/dashboard/report", {"start_date": START, "end_date": END},
    ),
}


def seed():
    with SessionLocal.begin() as db:
        if db.scalar(select(Tenant.id).limit(1)) is not None:
            raise RuntimeError("Expected an empty, migrated benchmark database")
        tenant = Tenant(name="Benchmark", slug="benchmark", seat_limit=5)
        user = User(email=EMAIL, display_name="Benchmark", password_hash=hash_password(PASSWORD))
        db.add_all([tenant, user])
        db.flush()
        organization = Organization(tenant_id=tenant.id, name=tenant.name)
        db.add(organization)
        db.flush()
        db.add(Membership(tenant_id=tenant.id, user_id=user.id,
                          organization_id=organization.id, role="tenant_admin"))
        visitor = EndUser(tenant_id=tenant.id, channel_type="web", external_id="baseline-user")
        assistants = [
            Assistant(tenant_id=tenant.id, organization_id=organization.id, name=f"Baseline {index:02d}")
            for index in range(ASSISTANTS)
        ]
        db.add_all([visitor, *assistants])
        db.flush()
        rows = [
            dict(tenant_id=tenant.id, organization_id=organization.id, assistant_id=assistant.id,
                 day=START + timedelta(days=offset), environment="production")
            for offset in range(DAYS)
            for assistant in assistants[:ACTIVE_ASSISTANTS]
        ]
        db.execute(DailyAssistantStat.__table__.insert(), [
            dict(row, conversations=5, ended=4, resolved=2, active_users=1) for row in rows
        ])
        db.execute(DailyAssistantActiveUser.__table__.insert(), [
            dict(row, end_user_id=visitor.id) for row in rows
        ])
        tenant_id = str(tenant.id)
    with engine.begin() as connection:
        for table in (Assistant, DailyAssistantStat, DailyAssistantActiveUser):
            connection.execute(text(f"ANALYZE {table.__tablename__}"))
    return tenant_id


def percentiles(samples):
    if not samples:
        return None
    ordered = sorted(samples)
    return {f"p{p}_ms": round(ordered[math.ceil(p / 100 * len(ordered)) - 1], 3) for p in (50, 95, 99)}


class SqlTimings:
    def __init__(self):
        self.samples = defaultdict(list)
        self.lock = threading.Lock()

    def before(self, _conn, _cursor, _statement, _params, context, _many):
        context.baseline_started = time.perf_counter()

    def after(self, _conn, _cursor, statement, _params, context, _many):
        elapsed = (time.perf_counter() - context.baseline_started) * 1000
        if statement.lstrip().upper().startswith("SELECT "):
            with self.lock:
                self.samples[" ".join(statement.split())].append(elapsed)

    def summary(self):
        ranked = sorted(self.samples.items(), key=lambda item: sum(item[1]), reverse=True)
        return {
            "select_calls": sum(map(len, self.samples.values())),
            "select_total_ms": round(sum(sum(samples) for samples in self.samples.values()), 3),
            "top_selects": [
                {"statement": sql, "calls": len(samples), "total_ms": round(sum(samples), 3),
                 **percentiles(samples)}
                for sql, samples in ranked[:5]
            ],
        }


def correct_payload(name, payload):
    if name == "assistant-list":
        return payload.get("total") == ASSISTANTS and len(payload.get("items", [])) == 20
    if len(payload.get("daily", [])) != DAYS:
        return False
    if name == "dashboard-overview":
        top = payload.get("top_assistants", [])
        return len(top) == 5 and all(item["trend"] == [5] * DAYS for item in top)
    return sum(row["conversations"] for row in payload.get("assistants", [])) == DAYS * ACTIVE_ASSISTANTS * 5


def measure(client, headers, name, concurrency, requests, warmup):
    path, params = ROUTES[name]

    def get(_index):
        started = time.perf_counter()
        try:
            response = client.get(path, params=params, headers=headers)
            elapsed = (time.perf_counter() - started) * 1000
            if response.status_code != 200:
                return f"http_{response.status_code}", elapsed
            if not correct_payload(name, response.json()):
                return "unexpected_payload", elapsed
            return "ok", elapsed
        except (KeyError, TypeError, ValueError) as error:
            return type(error).__name__, (time.perf_counter() - started) * 1000

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        warmup_errors = Counter(status for status, _ in pool.map(get, range(warmup)) if status != "ok")
        sql = SqlTimings()
        event.listen(engine, "before_cursor_execute", sql.before)
        event.listen(engine, "after_cursor_execute", sql.after)
        try:
            started = time.perf_counter()
            results = list(pool.map(get, range(requests)))
            elapsed = time.perf_counter() - started
        finally:
            event.remove(engine, "before_cursor_execute", sql.before)
            event.remove(engine, "after_cursor_execute", sql.after)

    successes = [duration for status, duration in results if status == "ok"]
    return {
        "route": path,
        "concurrency": concurrency,
        "requests": requests,
        "successes": len(successes),
        "errors": Counter(status for status, _ in results if status != "ok"),
        "warmup_errors": warmup_errors,
        "successful_requests_per_second": round(len(successes) / elapsed, 2),
        "latency": percentiles(successes),
        "sql": sql.summary(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=60, help="measured requests per route and concurrency")
    parser.add_argument("--warmup", type=int, default=10, help="excluded warmup requests per route and concurrency")
    parser.add_argument("--concurrency", type=int, nargs="+", default=[1, 5])
    args = parser.parse_args()
    if args.requests < 1 or args.warmup < 1 or any(count < 1 or count > 10 for count in args.concurrency):
        parser.error("use positive requests and warmup, and concurrency from 1 to 10")
    database = engine.url.database or ""
    if engine.dialect.name != "postgresql" or not re.fullmatch(r"zhideck_bench_[0-9a-f]{12}", database):
        parser.error("run through scripts/benchmark_control_plane.sh with its ephemeral PostgreSQL database")

    headers = {"X-Tenant-ID": seed()}
    with engine.connect() as connection:
        postgres = connection.scalar(text("SHOW server_version"))
        revision = connection.scalar(text("SELECT version_num FROM alembic_version"))

    with TestClient(app, raise_server_exceptions=False) as client:
        login = client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
        if login.status_code != 200 or not login.cookies:
            raise RuntimeError(f"Synthetic login failed (HTTP {login.status_code})")
        cases = [measure(client, headers, route, concurrency, args.requests, args.warmup)
                 for concurrency in args.concurrency for route in ROUTES]

    print(json.dumps({
        "recorded_at_utc": datetime.now(UTC).isoformat(),
        "postgres": postgres,
        "migration": revision,
        "fixture": {"tenants": 1, "assistants": ASSISTANTS, "days": DAYS,
                    "daily_stat_rows": DAYS * ACTIVE_ASSISTANTS, "active_user_rows": DAYS * ACTIVE_ASSISTANTS},
        "warmup_per_case": args.warmup,
        "cases": cases,
    }, indent=2))
    return int(any(case["errors"] or case["warmup_errors"] for case in cases))


if __name__ == "__main__":
    sys.exit(main())

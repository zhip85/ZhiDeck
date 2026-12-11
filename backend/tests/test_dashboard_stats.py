import unittest
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from zhideck.conversations import append_message, end_conversation
from zhideck.dashboard_stats import (
    prune_dashboard_history,
    rebuild_tenant_dashboard,
    refresh_daily_assistant_stats,
)
from zhideck.db import get_db
from zhideck.main import app
from zhideck.models import AuditEvent, Base, Membership, Organization, Tenant, TenantRole, User
from zhideck.models.assistants import Assistant
from zhideck.models.conversations import Conversation, EndUser, Message
from zhideck.models.dashboard import DailyAssistantActiveUser, DailyAssistantStat
from zhideck.models.jobs import Job
from zhideck.models.runtime import Run
from zhideck.models.usage import UsageFact, UsageRecord
from zhideck.schemas import UpdateTenantRequest
from zhideck.security import hash_password
from zhideck.worker.scheduler import dashboard_refresh_day

PASSWORD = "correct horse battery"
REPORT_DAY = date(2026, 3, 1)


class DashboardStatsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        event.listen(cls.engine, "connect", lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"))
        cls.session_factory = sessionmaker(bind=cls.engine, expire_on_commit=False)

        def override_get_db():
            with cls.session_factory() as session:
                yield session

        app.dependency_overrides[get_db] = override_get_db

    @classmethod
    def tearDownClass(cls) -> None:
        app.dependency_overrides.clear()
        cls.engine.dispose()

    def setUp(self) -> None:
        raw = self.engine.raw_connection()
        raw.cursor().execute("PRAGMA foreign_keys=OFF")
        raw.close()
        Base.metadata.drop_all(self.engine)
        Base.metadata.create_all(self.engine)
        raw = self.engine.raw_connection()
        raw.cursor().execute("PRAGMA foreign_keys=ON")
        raw.close()
        self.client = TestClient(app)
        with self.session_factory.begin() as db:
            tenant = Tenant(name="Acme", slug="acme", timezone="Asia/Shanghai")
            other_tenant = Tenant(name="Other", slug="other")
            admin = User(
                email="admin@example.com",
                display_name="Admin",
                password_hash=hash_password(PASSWORD),
            )
            member = User(
                email="employee@example.com",
                display_name="Employee",
                password_hash=hash_password(PASSWORD),
            )
            other_admin = User(
                email="other@example.com",
                display_name="Other Admin",
                password_hash=hash_password(PASSWORD),
            )
            platform_admin = User(
                email="platform@example.com",
                display_name="Platform Admin",
                password_hash=hash_password(PASSWORD),
                is_platform_admin=True,
            )
            db.add_all([tenant, other_tenant, admin, member, other_admin, platform_admin])
            db.flush()
            org = Organization(tenant_id=tenant.id, name="Acme")
            child_org = Organization(tenant_id=tenant.id, name="Sales")
            other_org = Organization(tenant_id=other_tenant.id, name="Other")
            db.add_all([org, child_org, other_org])
            db.flush()
            child_org.parent_id = org.id
            db.add_all([
                Membership(tenant_id=tenant.id, user_id=admin.id, organization_id=org.id, role="tenant_admin"),
                Membership(tenant_id=tenant.id, user_id=member.id, organization_id=org.id, role="employee"),
                Membership(tenant_id=other_tenant.id, user_id=other_admin.id, organization_id=other_org.id, role="tenant_admin"),
            ])
            assistant = Assistant(tenant_id=tenant.id, organization_id=org.id, name="Support")
            second_assistant = Assistant(tenant_id=tenant.id, organization_id=child_org.id, name="Sales")
            other_assistant = Assistant(tenant_id=other_tenant.id, organization_id=other_org.id, name="Private")
            db.add_all([assistant, second_assistant, other_assistant])
            db.flush()
            end_user = EndUser(tenant_id=tenant.id, channel_type="web", external_id="visitor-1")
            second_user = EndUser(tenant_id=tenant.id, channel_type="web", external_id="visitor-2")
            db.add_all([end_user, second_user])
            db.flush()
            first = datetime(2026, 2, 28, 17, tzinfo=UTC)  # 01:00 on the report day in Shanghai
            late = datetime(2026, 3, 1, 15, 59, tzinfo=UTC)
            facts = [
                Conversation(
                    tenant_id=tenant.id, assistant_id=assistant.id, environment="production", source="api",
                    end_user_id=end_user.id, status="resolved", started_at=first,
                ),
                Conversation(
                    tenant_id=tenant.id, assistant_id=assistant.id, environment="production", source="api",
                    end_user_id=end_user.id, status="abandoned", started_at=late,
                ),
                Conversation(
                    tenant_id=tenant.id, assistant_id=assistant.id, environment="production", source="debug",
                    end_user_id=second_user.id, status="resolved", started_at=first,
                ),
                Conversation(
                    tenant_id=tenant.id, assistant_id=second_assistant.id, environment="production", source="api",
                    end_user_id=second_user.id, status="handoff", started_at=first,
                ),
                Conversation(
                    tenant_id=tenant.id, assistant_id=assistant.id, environment="development", source="api",
                    end_user_id=second_user.id, status="resolved", started_at=first,
                ),
                Run(
                    tenant_id=tenant.id, assistant_id=assistant.id, environment="production", source="api",
                    status="succeeded", started_at=first, first_token_ms=120, latency_ms=300,
                ),
                Run(
                    tenant_id=tenant.id, assistant_id=assistant.id, environment="production", source="api",
                    status="failed", started_at=late, latency_ms=80,
                ),
                Run(
                    tenant_id=tenant.id, assistant_id=assistant.id, environment="development", source="api",
                    status="succeeded", started_at=first, first_token_ms=40,
                ),
                UsageFact(
                    request_id="usage-local-day",
                    tenant_id=tenant.id,
                    assistant_id=assistant.id,
                    environment="production",
                    source="live",
                    started_at=first,
                    points=Decimal("2.5000"),
                ),
                UsageRecord(
                    tenant_id=tenant.id,
                    day=REPORT_DAY - timedelta(days=1),
                    environment="production",
                    assistant_id=assistant.id,
                    source="live",
                    points=Decimal("2.5000"),
                ),
                UsageRecord(
                    tenant_id=tenant.id,
                    day=REPORT_DAY,
                    environment="production",
                    assistant_id=assistant.id,
                    source="live",
                    points=Decimal("99.0000"),
                ),
            ]
            for fact in facts:
                if isinstance(fact, (Conversation, Run, UsageFact)):
                    fact.dashboard_organization_id = (
                        child_org.id if fact.assistant_id == second_assistant.id else org.id
                    )
            db.add_all(facts)
            self.tenant_id = tenant.id
            self.organization_id = org.id
            self.child_organization_id = child_org.id
            self.assistant_id = assistant.id
            self.other_assistant_id = other_assistant.id

    def _login(self, email: str) -> dict[str, str]:
        response = self.client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
        self.assertEqual(response.status_code, 200, response.text)
        return {
            "X-CSRF-Token": self.client.cookies.get("zhideck_csrf"),
            "X-Tenant-ID": str(self.tenant_id),
        }

    def test_daily_rollup_is_idempotent_and_uses_tenant_local_day(self) -> None:
        with self.session_factory() as db:
            tenant = db.get(Tenant, self.tenant_id)
            refresh_daily_assistant_stats(db, tenant, REPORT_DAY)
            first = list(
                db.scalars(
                    select(DailyAssistantStat).where(
                        DailyAssistantStat.tenant_id == self.tenant_id,
                        DailyAssistantStat.day == REPORT_DAY,
                        DailyAssistantStat.environment == "production",
                    )
                )
            )
            def snapshot(rows):
                return sorted(
                    (
                        row.assistant_id, row.organization_id, row.organization_verified,
                        row.conversations, row.ended, row.resolved, row.handoff, row.abandoned,
                        row.active_users, row.points, row.call_count, row.success_count,
                        row.first_token_count, row.first_token_total_ms,
                        row.response_count, row.response_total_ms, row.average_first_token_ms,
                    )
                    for row in rows
                )

            first_snapshot = snapshot(first)
            refresh_daily_assistant_stats(db, tenant, REPORT_DAY)
            second = list(
                db.scalars(
                    select(DailyAssistantStat).where(
                        DailyAssistantStat.tenant_id == self.tenant_id,
                        DailyAssistantStat.day == REPORT_DAY,
                        DailyAssistantStat.environment == "production",
                    )
                )
            )
        self.assertEqual(len(first), 3)
        metrics = next(row for row in first if row.assistant_id == self.assistant_id and row.organization_verified)
        self.assertEqual(
            (
                metrics.conversations, metrics.ended, metrics.resolved, metrics.abandoned,
                metrics.active_users, metrics.points, metrics.call_count, metrics.success_count,
                metrics.average_first_token_ms,
            ),
            (2, 2, 1, 1, 1, Decimal("2.5000"), 2, 1, Decimal("120.00")),
        )
        self.assertEqual(
            sum(row.points for row in first if row.assistant_id == self.assistant_id),
            Decimal("101.5000"),
        )
        self.assertEqual(first_snapshot, snapshot(second))
        second_metrics = next(row for row in first if row.assistant_id != self.assistant_id)
        self.assertEqual((second_metrics.conversations, second_metrics.handoff), (1, 1))

    def test_rollup_matches_source_details(self) -> None:
        start = datetime(2026, 2, 28, 16, tzinfo=UTC)
        end = datetime(2026, 3, 1, 16, tzinfo=UTC)
        with self.session_factory() as db:
            refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), REPORT_DAY)
            stat = db.scalar(select(DailyAssistantStat).where(
                DailyAssistantStat.tenant_id == self.tenant_id,
                DailyAssistantStat.day == REPORT_DAY,
                DailyAssistantStat.assistant_id == self.assistant_id,
                DailyAssistantStat.environment == "production",
                DailyAssistantStat.organization_id == self.organization_id,
                DailyAssistantStat.organization_verified.is_(True),
            ))
            conversations = db.scalars(select(Conversation).where(
                Conversation.tenant_id == self.tenant_id,
                Conversation.assistant_id == self.assistant_id,
                Conversation.dashboard_organization_id == self.organization_id,
                Conversation.environment == "production",
                Conversation.source != "debug",
                Conversation.deleted_at.is_(None),
                Conversation.started_at >= start,
                Conversation.started_at < end,
            )).all()
            runs = db.scalars(select(Run).where(
                Run.tenant_id == self.tenant_id,
                Run.assistant_id == self.assistant_id,
                Run.dashboard_organization_id == self.organization_id,
                Run.environment == "production",
                Run.source != "debug",
                Run.started_at >= start,
                Run.started_at < end,
            )).all()
            facts = db.scalars(select(UsageFact).where(
                UsageFact.tenant_id == self.tenant_id,
                UsageFact.assistant_id == self.assistant_id,
                UsageFact.dashboard_organization_id == self.organization_id,
                UsageFact.environment == "production",
                UsageFact.started_at >= start,
                UsageFact.started_at < end,
            )).all()
            self.assertIsNotNone(stat)
            self.assertEqual(stat.conversations, len(conversations))
            self.assertEqual(stat.ended, sum(c.status in {"resolved", "handoff", "abandoned"} for c in conversations))
            self.assertEqual(stat.resolved, sum(c.status == "resolved" for c in conversations))
            self.assertEqual(stat.handoff, sum(c.status == "handoff" for c in conversations))
            self.assertEqual(stat.abandoned, sum(c.status == "abandoned" for c in conversations))
            self.assertEqual(stat.active_users, len({c.end_user_id for c in conversations if c.end_user_id}))
            self.assertEqual(stat.points, sum((fact.points for fact in facts), Decimal(0)))
            self.assertEqual(stat.call_count, len(runs))
            self.assertEqual(stat.success_count, sum(run.status == "succeeded" for run in runs))
            self.assertEqual(stat.first_token_count, sum(run.first_token_ms is not None for run in runs))
            self.assertEqual(stat.first_token_total_ms, sum(run.first_token_ms or 0 for run in runs))

    def test_overview_filters_environment_organization_and_tenant_scope(self) -> None:
        with self.session_factory() as db:
            refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), REPORT_DAY)
        headers = self._login("admin@example.com")
        overview = self.client.get(
            "/api/v1/dashboard/overview",
            params={"environment": "production", "start_date": REPORT_DAY.isoformat(), "end_date": REPORT_DAY.isoformat()},
            headers=headers,
        )
        self.assertEqual(overview.status_code, 200, overview.text)
        self.assertEqual(overview.json()["current"]["conversations"], 3)
        self.assertEqual(overview.json()["current"]["active_users"], 2)
        self.assertEqual(overview.json()["current"]["points"], "101.5000")
        self.assertEqual(
            {item["name"]: item["trend"] for item in overview.json()["top_assistants"]},
            {"Support": [2], "Sales": [1]},
        )

        selected_org = self.client.get(
            "/api/v1/dashboard/overview",
            params={
                "environment": "production",
                "start_date": REPORT_DAY.isoformat(),
                "end_date": REPORT_DAY.isoformat(),
                "organization_id": str(self.organization_id),
            },
            headers=headers,
        )
        self.assertEqual(selected_org.status_code, 200, selected_org.text)
        self.assertEqual(selected_org.json()["current"]["conversations"], 2)
        self.assertEqual(
            {item["name"]: item["trend"] for item in selected_org.json()["top_assistants"]},
            {"Support": [2]},
        )

        development = self.client.get(
            "/api/v1/dashboard/overview",
            params={"environment": "development", "start_date": REPORT_DAY.isoformat(), "end_date": REPORT_DAY.isoformat()},
            headers=headers,
        )
        self.assertEqual(development.status_code, 200, development.text)
        self.assertEqual(development.json()["current"]["conversations"], 1)
        self.assertEqual(development.json()["top_assistants"][0]["trend"], [1])

        hidden_assistant = self.client.get(
            "/api/v1/dashboard/report",
            params={"assistant_id": str(self.other_assistant_id)},
            headers=headers,
        )
        self.assertEqual(hidden_assistant.status_code, 404)

    def test_organization_scope_excludes_unpermitted_organization_metrics(self) -> None:
        with self.session_factory.begin() as db:
            role = TenantRole(
                tenant_id=self.tenant_id,
                name="Sales dashboard",
                scope="organization",
                scope_organization_id=self.child_organization_id,
                permissions={"dashboard": ["view"]},
            )
            db.add(role)
            db.flush()
            membership = db.scalar(
                select(Membership).join(User).where(User.email == "employee@example.com")
            )
            membership.custom_role_id = role.id
            membership.organization_id = self.child_organization_id
            db.get(Assistant, self.assistant_id).visibility = "all"
            refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), REPORT_DAY)
        headers = self._login("employee@example.com")
        params = {"environment": "production", "start_date": REPORT_DAY.isoformat(), "end_date": REPORT_DAY.isoformat()}
        overview = self.client.get("/api/v1/dashboard/overview", params=params, headers=headers)
        self.assertEqual(overview.status_code, 200, overview.text)
        self.assertEqual(overview.json()["current"]["conversations"], 1)
        self.assertEqual(overview.json()["current"]["points"], "0.0000")
        self.assertEqual(
            {item["name"]: item["trend"] for item in overview.json()["top_assistants"]},
            {"Sales": [1]},
        )
        report = self.client.get("/api/v1/dashboard/report", params=params, headers=headers)
        self.assertEqual(report.status_code, 200, report.text)
        self.assertEqual([assistant["name"] for assistant in report.json()["assistants"]], ["Sales"])
        denied = self.client.get(
            "/api/v1/dashboard/overview", params={**params, "organization_id": str(self.organization_id)}, headers=headers
        )
        self.assertEqual(denied.status_code, 404)
        filters = self.client.get("/api/v1/dashboard/filters", headers=headers)
        self.assertEqual(filters.status_code, 200, filters.text)
        self.assertEqual([item["name"] for item in filters.json()["assistants"]], ["Sales"])
        shared = self.client.get(
            "/api/v1/dashboard/overview", params={**params, "assistant_id": str(self.assistant_id)}, headers=headers
        )
        self.assertEqual(shared.status_code, 404)

    def test_organization_transfer_does_not_expose_old_organization_rollups(self) -> None:
        with self.session_factory() as db:
            refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), REPORT_DAY)
            role = TenantRole(
                tenant_id=self.tenant_id, name="Sales dashboard", scope="organization",
                scope_organization_id=self.child_organization_id, permissions={"dashboard": ["view"]},
            )
            db.add(role)
            db.flush()
            membership = db.scalar(select(Membership).join(User).where(User.email == "employee@example.com"))
            membership.custom_role_id = role.id
            membership.organization_id = self.child_organization_id
            db.get(Assistant, self.assistant_id).organization_id = self.child_organization_id
            db.add(Run(
                tenant_id=self.tenant_id, assistant_id=self.assistant_id, environment="production",
                dashboard_organization_id=self.child_organization_id, source="api", status="succeeded",
                started_at=datetime(2026, 3, 2, 4, tzinfo=UTC), latency_ms=50,
            ))
            db.commit()
            refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), REPORT_DAY)
            refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), REPORT_DAY + timedelta(days=1))
        headers = self._login("employee@example.com")
        params = {"environment": "production", "start_date": str(REPORT_DAY), "end_date": str(REPORT_DAY)}
        overview = self.client.get("/api/v1/dashboard/overview", params=params, headers=headers)
        self.assertEqual(overview.status_code, 200, overview.text)
        self.assertEqual(overview.json()["current"]["conversations"], 1)
        self.assertEqual(overview.json()["current"]["active_users"], 1)
        report = self.client.get("/api/v1/dashboard/report", params=params, headers=headers)
        self.assertEqual(report.status_code, 200, report.text)
        self.assertEqual(report.json()["daily"][0]["conversations"], 1)
        self.assertEqual([item["name"] for item in report.json()["assistants"]], ["Sales"])

        class FrozenDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 3, 15, 12, tzinfo=UTC).astimezone(tz)

        with patch("zhideck.api.dashboard.datetime", FrozenDateTime):
            detail = self.client.get(
                f"/api/v1/dashboard/assistants/{self.assistant_id}", headers=headers,
                params={"environment": "production"},
            )
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()["month"]["call_count"], 1)
        self.assertEqual(detail.json()["month"]["average_response_ms"], 50)

    def test_same_day_transfer_and_unattributed_history(self) -> None:
        with self.session_factory() as db:
            role = TenantRole(
                tenant_id=self.tenant_id, name="Sales dashboard", scope="organization",
                scope_organization_id=self.child_organization_id, permissions={"dashboard": ["view"]},
            )
            db.add(role)
            db.flush()
            membership = db.scalar(select(Membership).join(User).where(User.email == "employee@example.com"))
            membership.custom_role_id = role.id
            membership.organization_id = self.child_organization_id
            assistant = db.get(Assistant, self.assistant_id)
            assistant.organization_id = self.child_organization_id
            user = db.scalar(select(EndUser).where(EndUser.external_id == "visitor-1"))
            db.add_all([
                Conversation(
                    tenant_id=self.tenant_id, assistant_id=assistant.id, environment="production", source="api",
                    dashboard_organization_id=self.child_organization_id, end_user_id=user.id,
                    status="resolved", started_at=datetime(2026, 3, 1, 8, tzinfo=UTC),
                ),
                Conversation(
                    tenant_id=self.tenant_id, assistant_id=assistant.id, environment="production", source="api",
                    status="resolved", started_at=datetime(2026, 3, 1, 9, tzinfo=UTC),
                ),
                Run(
                    tenant_id=self.tenant_id, assistant_id=assistant.id, environment="production", source="api",
                    dashboard_organization_id=self.child_organization_id, status="succeeded",
                    latency_ms=50, started_at=datetime(2026, 3, 1, 8, tzinfo=UTC),
                ),
                UsageFact(
                    request_id="after-transfer", tenant_id=self.tenant_id, assistant_id=assistant.id,
                    dashboard_organization_id=self.child_organization_id, environment="production", source="api",
                    started_at=datetime(2026, 3, 1, 8, tzinfo=UTC), points=Decimal("3"),
                ),
                UsageRecord(
                    tenant_id=self.tenant_id, assistant_id=assistant.id, environment="production", source="api",
                    day=REPORT_DAY, points=Decimal("3"),
                ),
            ])
            db.commit()
            tenant = db.get(Tenant, self.tenant_id)
            refresh_daily_assistant_stats(db, tenant, REPORT_DAY)
            refresh_daily_assistant_stats(db, tenant, REPORT_DAY)

        params = {"environment": "production", "start_date": str(REPORT_DAY), "end_date": str(REPORT_DAY)}
        response = self.client.get("/api/v1/dashboard/overview", params=params, headers=self._login("employee@example.com"))
        self.assertEqual(response.status_code, 200, response.text)
        current = response.json()["current"]
        self.assertEqual((current["conversations"], current["active_users"], current["call_count"], current["points"]),
                         (2, 2, 1, "3.0000"))
        filters = self.client.get("/api/v1/dashboard/filters", headers=self._login("employee@example.com"))
        option = next(item for item in filters.json()["assistants"] if item["id"] == str(self.assistant_id))
        self.assertEqual(option["organization_ids"], [str(self.child_organization_id)])
        filters = self.client.get("/api/v1/dashboard/filters", headers=self._login("admin@example.com"))
        option = next(item for item in filters.json()["assistants"] if item["id"] == str(self.assistant_id))
        self.assertEqual(set(option["organization_ids"]), {str(self.organization_id), str(self.child_organization_id)})
        response = self.client.get("/api/v1/dashboard/overview", params=params, headers=self._login("admin@example.com"))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["current"]["conversations"], 5)
        response = self.client.get(
            "/api/v1/dashboard/overview",
            params={**params, "organization_id": str(self.child_organization_id)},
            headers=self._login("admin@example.com"),
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["current"]["conversations"], 2)

    def test_same_day_transfer_after_zero_rollup_uses_new_organization(self) -> None:
        day = REPORT_DAY + timedelta(days=10)
        with self.session_factory() as db:
            tenant = db.get(Tenant, self.tenant_id)
            refresh_daily_assistant_stats(db, tenant, day)
            assistant = db.get(Assistant, self.assistant_id)
            assistant.organization_id = self.child_organization_id
            db.add(Conversation(
                tenant_id=self.tenant_id, assistant_id=assistant.id,
                dashboard_organization_id=self.child_organization_id, environment="production", source="api",
                status="resolved", started_at=datetime(2026, 3, 11, 8, tzinfo=UTC),
            ))
            db.commit()
            refresh_daily_assistant_stats(db, tenant, day)
            stat = db.scalar(select(DailyAssistantStat).where(
                DailyAssistantStat.assistant_id == assistant.id, DailyAssistantStat.day == day,
                DailyAssistantStat.environment == "production",
            ))
            self.assertEqual((stat.organization_id, stat.conversations), (self.child_organization_id, 1))

    def test_removed_organization_preserves_retained_history(self) -> None:
        day = (datetime.now(UTC) - timedelta(days=200)).date()
        with self.session_factory() as db:
            old_org = Organization(tenant_id=self.tenant_id, name="Removed")
            db.add(old_org)
            db.flush()
            old_org_id = old_org.id
            conversation = Conversation(
                tenant_id=self.tenant_id, assistant_id=self.assistant_id, dashboard_organization_id=old_org.id,
                environment="production", source="api", status="resolved",
                started_at=datetime.combine(day, datetime.min.time(), tzinfo=UTC) + timedelta(hours=4),
            )
            db.add(conversation)
            db.commit()
            refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), day)
            db.delete(conversation)
            db.commit()
            db.delete(old_org)
            db.commit()
            stat = db.scalar(select(DailyAssistantStat).where(
                DailyAssistantStat.assistant_id == self.assistant_id, DailyAssistantStat.day == day,
                DailyAssistantStat.environment == "production",
            ))
            self.assertEqual((stat.organization_id, stat.conversations), (old_org_id, 1))
            rebuild_tenant_dashboard(db, db.get(Tenant, self.tenant_id))
            self.assertEqual(db.get(DailyAssistantStat, stat.id).conversations, 1)

            role = TenantRole(
                tenant_id=self.tenant_id, name="Assistant dashboard", scope="assistant",
                scope_assistant_ids=[str(self.assistant_id)], permissions={"dashboard": ["view"]},
            )
            db.add(role)
            db.flush()
            db.scalar(select(Membership).join(User).where(User.email == "employee@example.com")).custom_role_id = role.id
            db.commit()
        params = {"environment": "production", "start_date": str(day), "end_date": str(day)}
        response = self.client.get("/api/v1/dashboard/overview", params=params, headers=self._login("employee@example.com"))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["current"]["conversations"], 0)
        response = self.client.get("/api/v1/dashboard/overview", params=params, headers=self._login("admin@example.com"))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["current"]["conversations"], 1)

    def test_portal_production_usage_is_included(self) -> None:
        first = datetime(2026, 2, 28, 17, tzinfo=UTC)
        with self.session_factory() as db:
            portal_user = EndUser(tenant_id=self.tenant_id, channel_type="portal", external_id="employee")
            db.add(portal_user)
            db.flush()
            db.add_all([
                Conversation(
                    tenant_id=self.tenant_id, assistant_id=self.assistant_id, environment="production",
                    dashboard_organization_id=self.organization_id, source="portal",
                    end_user_id=portal_user.id, status="resolved", started_at=first,
                ),
                Run(
                    tenant_id=self.tenant_id, assistant_id=self.assistant_id, environment="production",
                    dashboard_organization_id=self.organization_id, source="portal",
                    status="succeeded", started_at=first, first_token_ms=80,
                ),
                UsageFact(
                    request_id="portal-usage", tenant_id=self.tenant_id, assistant_id=self.assistant_id,
                    dashboard_organization_id=self.organization_id, environment="production",
                    source="portal", started_at=first, points=Decimal("3"),
                ),
                UsageRecord(
                    tenant_id=self.tenant_id, assistant_id=self.assistant_id, environment="production",
                    source="portal", day=first.date(), points=Decimal("3"),
                ),
            ])
            db.commit()
            refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), REPORT_DAY)
            stat = db.scalar(select(DailyAssistantStat).where(
                DailyAssistantStat.assistant_id == self.assistant_id, DailyAssistantStat.day == REPORT_DAY,
                DailyAssistantStat.environment == "production", DailyAssistantStat.organization_verified.is_(True),
            ))
            self.assertEqual(
                (stat.conversations, stat.resolved, stat.active_users, stat.call_count, stat.points),
                (3, 2, 2, 3, Decimal("5.5000")),
            )

    def test_late_status_change_preserves_expired_source_contributions_and_reopens(self) -> None:
        now = datetime.now(UTC)
        day = (now - timedelta(days=200)).date()
        with self.session_factory() as db:
            started = datetime.combine(day, datetime.min.time(), tzinfo=UTC) + timedelta(hours=4)
            live = Conversation(
                tenant_id=self.tenant_id, assistant_id=self.assistant_id, environment="production",
                source="api", status="in_progress", started_at=started,
            )
            expired = Conversation(
                tenant_id=self.tenant_id, assistant_id=self.assistant_id, environment="production",
                source="api", status="resolved", started_at=started,
            )
            db.add_all([live, expired])
            db.flush()
            db.add(Message(tenant_id=self.tenant_id, conversation_id=live.id, seq=1, role="assistant", content="ok"))
            db.commit()
            refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), day)
            db.delete(expired)
            db.commit()
            end_conversation(db, live, now)
            db.commit()
            stat = db.scalar(select(DailyAssistantStat).where(
                DailyAssistantStat.assistant_id == self.assistant_id, DailyAssistantStat.day == day,
                DailyAssistantStat.environment == "production",
            ))
            self.assertEqual((stat.conversations, stat.resolved, stat.ended), (2, 2, 2))
            with patch("zhideck.conversations.store_text", return_value="again"):
                append_message(db, live, "user", "again")
            db.commit()
            db.refresh(stat)
            self.assertEqual((stat.conversations, stat.resolved, stat.ended), (2, 1, 1))

    def test_late_status_change_updates_only_its_organization(self) -> None:
        now = datetime.now(UTC)
        day = (now - timedelta(days=200)).date()
        started = datetime.combine(day, datetime.min.time(), tzinfo=UTC) + timedelta(hours=4)
        with self.session_factory() as db:
            conversations = [
                Conversation(
                    tenant_id=self.tenant_id, assistant_id=self.assistant_id, environment="production",
                    dashboard_organization_id=org_id, source="api", status="in_progress", started_at=started,
                )
                for org_id in (self.organization_id, self.child_organization_id)
            ]
            db.add_all(conversations)
            db.flush()
            db.add(Message(tenant_id=self.tenant_id, conversation_id=conversations[1].id, seq=1, role="assistant", content="ok"))
            db.commit()
            refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), day)
            end_conversation(db, conversations[1], now)
            db.commit()
            stats = db.scalars(select(DailyAssistantStat).where(
                DailyAssistantStat.assistant_id == self.assistant_id, DailyAssistantStat.day == day,
                DailyAssistantStat.environment == "production",
            )).all()
            self.assertEqual({stat.organization_id: stat.resolved for stat in stats}, {
                self.organization_id: 0, self.child_organization_id: 1,
            })

    def test_late_status_refresh_job_repairs_rebuildable_day(self) -> None:
        now = datetime.now(UTC)
        day = (now - timedelta(days=4)).date()
        with self.session_factory() as db:
            conversation = Conversation(
                tenant_id=self.tenant_id, assistant_id=self.assistant_id, environment="production",
                source="api", status="in_progress",
                started_at=datetime.combine(day, datetime.min.time(), tzinfo=UTC) + timedelta(hours=4),
            )
            db.add(conversation)
            db.flush()
            db.add(Message(tenant_id=self.tenant_id, conversation_id=conversation.id, seq=1, role="assistant", content="ok"))
            db.commit()
            refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), day)
            stat = db.scalar(select(DailyAssistantStat).where(
                DailyAssistantStat.assistant_id == self.assistant_id, DailyAssistantStat.day == day,
                DailyAssistantStat.environment == "production",
            ))
            stat.conversations = 0
            db.commit()
            end_conversation(db, conversation, now)
            db.rollback()
            self.assertIsNone(db.scalar(select(Job).where(Job.kind == "dashboard.refresh_day")))
            end_conversation(db, conversation, now)
            db.commit()
            job = db.scalar(select(Job).where(Job.kind == "dashboard.refresh_day"))
            self.assertIsNotNone(job)
            dashboard_refresh_day(db, job.payload)
            db.expire_all()
            stat = db.scalar(select(DailyAssistantStat).where(
                DailyAssistantStat.assistant_id == self.assistant_id, DailyAssistantStat.day == day,
                DailyAssistantStat.environment == "production",
            ))
            self.assertEqual((stat.conversations, stat.ended, stat.resolved), (1, 1, 1))

    def test_assistant_metrics_include_last_full_month(self) -> None:
        class FrozenDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 3, 15, 12, tzinfo=UTC).astimezone(tz)

        previous_day = date(2026, 2, 15)
        started = datetime(2026, 2, 15, 4, tzinfo=UTC)
        with self.session_factory() as db:
            db.add_all([
                Run(
                    tenant_id=self.tenant_id, assistant_id=self.assistant_id, environment="production",
                    source="api", status="succeeded", started_at=started, latency_ms=100,
                ),
                Run(
                    tenant_id=self.tenant_id, assistant_id=self.assistant_id, environment="production",
                    source="api", status="failed", started_at=started, latency_ms=300,
                ),
                UsageRecord(
                    tenant_id=self.tenant_id, assistant_id=self.assistant_id, environment="production",
                    source="api", day=previous_day, points=Decimal("6"),
                ),
            ])
            db.commit()
            tenant = db.get(Tenant, self.tenant_id)
            refresh_daily_assistant_stats(db, tenant, previous_day)
            refresh_daily_assistant_stats(db, tenant, REPORT_DAY)
            expired_run = db.scalar(select(Run).where(
                Run.assistant_id == self.assistant_id,
                Run.started_at == started,
                Run.latency_ms == 100,
            ))
            db.delete(expired_run)
            db.commit()
        with patch("zhideck.api.dashboard.datetime", FrozenDateTime):
            response = self.client.get(
                f"/api/v1/dashboard/assistants/{self.assistant_id}",
                params={"environment": "production"},
                headers=self._login("admin@example.com"),
            )
        self.assertEqual(response.status_code, 200, response.text)
        month, previous = response.json()["month"], response.json()["previous_month"]
        self.assertEqual((month["call_count"], month["average_response_ms"]), (2, 190))
        self.assertEqual(
            (previous["call_count"], previous["success_rate"], previous["average_response_ms"], previous["points_per_call"]),
            (2, 50, 200, "3.0000"),
        )
        class NoPreviousDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 1, 15, 12, tzinfo=UTC).astimezone(tz)

        with patch("zhideck.api.dashboard.datetime", NoPreviousDateTime):
            empty_previous = self.client.get(
                f"/api/v1/dashboard/assistants/{self.assistant_id}",
                headers=self._login("admin@example.com"),
            )
        self.assertEqual(empty_previous.status_code, 200, empty_previous.text)
        self.assertIsNone(empty_previous.json()["previous_month"])

    def test_legacy_response_time_without_persisted_sum_is_unavailable(self) -> None:
        class FrozenDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 3, 15, 12, tzinfo=UTC).astimezone(tz)

        with self.session_factory() as db:
            refresh_daily_assistant_stats(db, db.get(Tenant, self.tenant_id), REPORT_DAY)
            stat = db.scalar(select(DailyAssistantStat).where(
                DailyAssistantStat.assistant_id == self.assistant_id, DailyAssistantStat.day == REPORT_DAY,
                DailyAssistantStat.environment == "production", DailyAssistantStat.call_count > 0,
            ))
            stat.response_count = None
            stat.response_total_ms = None
            db.commit()
        with patch("zhideck.api.dashboard.datetime", FrozenDateTime):
            response = self.client.get(
                f"/api/v1/dashboard/assistants/{self.assistant_id}", headers=self._login("admin@example.com"),
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["month"]["call_count"], 2)
        self.assertIsNone(response.json()["month"]["average_response_ms"])

    def test_exact_usage_crossing_utc_midnight_is_not_counted_twice(self) -> None:
        day = date(2026, 3, 3)
        with self.session_factory() as db:
            db.add_all([
                UsageFact(
                    request_id="cross-midnight",
                    tenant_id=self.tenant_id,
                    assistant_id=self.assistant_id,
                    environment="production",
                    source="live",
                    started_at=datetime(2026, 3, 3, 20, tzinfo=UTC),
                    points=Decimal("4"),
                ),
                UsageRecord(
                    tenant_id=self.tenant_id,
                    assistant_id=self.assistant_id,
                    environment="production",
                    source="live",
                    day=day,
                    points=Decimal("7"),
                ),
            ])
            db.commit()
            tenant = db.get(Tenant, self.tenant_id)
            refresh_daily_assistant_stats(db, tenant, day)
            refresh_daily_assistant_stats(db, tenant, day + timedelta(days=1))
            points = list(db.scalars(
                select(DailyAssistantStat.points).where(
                    DailyAssistantStat.assistant_id == self.assistant_id,
                    DailyAssistantStat.environment == "production",
                    DailyAssistantStat.day.in_([day, day + timedelta(days=1)]),
                ).order_by(DailyAssistantStat.day)
            ))
        self.assertEqual(points, [Decimal("3.0000"), Decimal("4.0000")])

    def test_rebuild_covers_current_and_previous_year(self) -> None:
        now = datetime(2026, 3, 1, 12, tzinfo=UTC)
        with self.session_factory() as db, patch("zhideck.dashboard_stats.refresh_daily_assistant_stats") as refresh:
            rebuild_tenant_dashboard(db, db.get(Tenant, self.tenant_id), now=now)
        self.assertEqual(refresh.call_count, 730)
        self.assertEqual(refresh.call_args_list[0].args[2], now.date() - timedelta(days=729))
        self.assertEqual(refresh.call_args_list[-1].args[2], now.date())

    def test_rebuild_preserves_existing_rollup_after_source_retention(self) -> None:
        now = datetime(2026, 3, 1, 12, tzinfo=UTC)
        old_day = now.date() - timedelta(days=700)
        with self.session_factory() as db:
            db.add(DailyAssistantStat(
                tenant_id=self.tenant_id, organization_id=self.organization_id, assistant_id=self.assistant_id,
                environment="production", day=old_day, conversations=7,
            ))
            db.commit()
            with patch("zhideck.dashboard_stats.refresh_daily_assistant_stats") as refresh:
                rebuild_tenant_dashboard(db, db.get(Tenant, self.tenant_id), now=now)
            self.assertNotIn(old_day, [call.args[2] for call in refresh.call_args_list])
            self.assertEqual(db.scalar(select(DailyAssistantStat.conversations).where(
                DailyAssistantStat.tenant_id == self.tenant_id, DailyAssistantStat.day == old_day,
            )), 7)

    def test_year_overview_includes_full_previous_year(self) -> None:
        previous_start = REPORT_DAY - timedelta(days=729)
        with self.session_factory.begin() as db:
            db.add(DailyAssistantStat(
                tenant_id=self.tenant_id, organization_id=self.organization_id, assistant_id=self.assistant_id,
                environment="production", day=previous_start, conversations=7,
            ))
        response = self.client.get(
            "/api/v1/dashboard/overview",
            params={
                "environment": "production",
                "start_date": (REPORT_DAY - timedelta(days=364)).isoformat(),
                "end_date": REPORT_DAY.isoformat(),
            },
            headers=self._login("admin@example.com"),
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["previous"]["conversations"], 7)

    def test_dashboard_permission_and_timezone_validation(self) -> None:
        headers = self._login("employee@example.com")
        denied = self.client.get("/api/v1/dashboard/filters", headers=headers)
        self.assertEqual(denied.status_code, 403)
        with self.assertRaises(ValueError):
            UpdateTenantRequest(timezone="Not/A-Timezone")

    def test_platform_can_set_tenant_timezone_and_timezone_change_schedules_rebuild(self) -> None:
        platform_headers = self._login("platform@example.com")
        created = self.client.post(
            "/api/v1/platform/tenants",
            headers=platform_headers,
            json={
                "name": "Tokyo Workspace",
                "slug": "tokyo-workspace",
                "seat_limit": 5,
                "timezone": "Asia/Tokyo",
                "admin_email": "tokyo-admin@example.com",
                "admin_name": "Tokyo Admin",
                "admin_password": "a-long-safe-password",
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()["timezone"], "Asia/Tokyo")

        updated = self.client.patch(
            f"/api/v1/platform/tenants/{self.tenant_id}",
            headers=platform_headers,
            json={"timezone": "America/Los_Angeles"},
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["timezone"], "America/Los_Angeles")
        with self.session_factory() as db:
            audit = db.scalar(
                select(AuditEvent).where(
                    AuditEvent.action == "tenant.updated",
                    AuditEvent.tenant_id.is_(None),
                )
            )
            self.assertEqual(audit.details["timezone"], "Asia/Shanghai → America/Los_Angeles")
            rebuild = db.scalar(
                select(Job).where(Job.kind == "dashboard.rebuild", Job.tenant_id == self.tenant_id)
            )
            self.assertIsNotNone(rebuild)

    def test_dashboard_retention_prunes_daily_active_user_facts(self) -> None:
        now = datetime(2026, 3, 1, tzinfo=UTC)
        old_day = now.date() - timedelta(days=734)
        retained_day = now.date() - timedelta(days=700)
        with self.session_factory() as db:
            end_user_id = db.scalar(select(EndUser.id).where(EndUser.tenant_id == self.tenant_id))
            for day in (old_day, retained_day):
                db.add(DailyAssistantActiveUser(
                    tenant_id=self.tenant_id,
                    environment="production",
                    day=day,
                    organization_id=self.organization_id,
                    assistant_id=self.assistant_id,
                    end_user_id=end_user_id,
                ))
            db.add(UsageFact(
                request_id="old-usage-fact",
                tenant_id=self.tenant_id,
                assistant_id=self.assistant_id,
                environment="production",
                source="live",
                started_at=datetime.combine(old_day, datetime.min.time(), tzinfo=UTC),
                points=Decimal("1"),
            ))
            db.commit()
            prune_dashboard_history(db, now=now)
            self.assertIsNone(db.scalar(select(DailyAssistantActiveUser).where(
                DailyAssistantActiveUser.tenant_id == self.tenant_id,
                DailyAssistantActiveUser.day == old_day,
            )))
            self.assertIsNone(db.get(UsageFact, "old-usage-fact"))
            self.assertIsNotNone(db.scalar(select(DailyAssistantActiveUser).where(
                DailyAssistantActiveUser.tenant_id == self.tenant_id,
                DailyAssistantActiveUser.day == retained_day,
            )))


if __name__ == "__main__":
    unittest.main()

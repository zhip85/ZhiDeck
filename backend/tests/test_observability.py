"""T-123: metrics, structured logs and their redaction."""

import io
import json
import logging
import re
import threading
import unittest
from datetime import UTC, datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import httpx
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from isolation import disable_external_integrations
from zhideck import health_probe, logging_setup, metrics
from zhideck.config import settings
from zhideck.db import get_db
from zhideck.main import app
from zhideck.models import Base
from zhideck.models.health import HealthProbe
from zhideck.models.jobs import Job
from zhideck.worker.queue import claim_jobs, enqueue, execute_job, job_handler
from zhideck.worker.runner import _MetricsHandler, start_metrics_server

SENTINEL_KEY = "sk-SENTINEL1234567890abcdef"
SENTINEL_BODY = "我的身份证号是110101199001011234请帮我查询理赔进度"


def lines(text: str) -> dict[str, str]:
    return {line.split(" ")[0]: line for line in text.splitlines() if line and not line.startswith("#")}


class MetricsFormatTests(unittest.TestCase):
    def test_counter_gauge_and_histogram_render_in_the_prometheus_text_format(self) -> None:
        counter = metrics.Counter("t123_c_total", "c", ("a",))
        histogram = metrics.Histogram("t123_h_seconds", "h", ("a",), (0.1, 1.0))
        counter.inc(a="x")
        counter.inc(2, a="x")
        histogram.observe(0.05, a="x")
        histogram.observe(0.5, a="x")
        text = "\n".join([*counter.render(), *histogram.render()])
        self.assertIn('t123_c_total{a="x"} 3.0', text)
        self.assertIn('t123_h_seconds_bucket{a="x",le="0.1"} 1', text)
        self.assertIn('t123_h_seconds_bucket{a="x",le="1.0"} 2', text)
        self.assertIn('t123_h_seconds_bucket{a="x",le="+Inf"} 2', text)
        self.assertIn('t123_h_seconds_count{a="x"} 2', text)
        self.assertIn("# TYPE t123_h_seconds histogram", text)

    def test_label_values_are_escaped_and_wrong_labels_are_rejected(self) -> None:
        counter = metrics.Counter("t123_e_total", "e", ("a",))
        counter.inc(a='q"\n\\')
        self.assertIn('a="q\\"\\n\\\\"', "\n".join(counter.render()))
        with self.assertRaises(ValueError):
            counter.inc(b="x")

    def test_tenant_labels_stop_at_the_cap_and_fold_into_other(self) -> None:
        metrics._tenants.clear()
        original = settings.metrics_tenant_label_limit
        settings.metrics_tenant_label_limit = 2
        self.addCleanup(setattr, settings, "metrics_tenant_label_limit", original)
        self.addCleanup(metrics._tenants.clear)
        self.assertEqual([metrics.tenant_label(i) for i in ("t1", "t2", "t3", "t1")], ["t1", "t2", "other", "t1"])
        self.assertEqual(metrics.tenant_label(None), "none")


class DependencyMetricTests(unittest.TestCase):
    def test_metered_transport_counts_calls_and_treats_5xx_and_transport_errors_as_errors(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/boom":
                raise httpx.ConnectError("down")
            return httpx.Response(503 if request.url.path == "/bad" else 200)

        client = httpx.Client(base_url="http://dep.test", transport=metrics.metered("t123dep", httpx.MockTransport(handler)))
        client.get("/ok")
        client.get("/bad")
        with self.assertRaises(httpx.ConnectError):
            client.get("/boom")
        text = metrics.render()
        self.assertIn('beework_dependency_calls_total{dependency="t123dep",outcome="ok"} 1.0', text)
        self.assertIn('beework_dependency_calls_total{dependency="t123dep",outcome="error"} 2.0', text)
        self.assertIn('beework_dependency_call_duration_seconds_count{dependency="t123dep"} 3', text)


class ApiObservabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        disable_external_integrations()
        cls.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        cls.session_factory = sessionmaker(bind=cls.engine, expire_on_commit=False)
        Base.metadata.create_all(cls.engine)

        def override():
            with cls.session_factory() as db:
                yield db

        app.dependency_overrides[get_db] = override
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls) -> None:
        app.dependency_overrides.pop(get_db, None)
        cls.engine.dispose()

    def setUp(self) -> None:
        for name in ("metrics_token",):
            self.addCleanup(setattr, settings, name, getattr(settings, name))
        self.addCleanup(setattr, settings, "metrics_enabled", settings.metrics_enabled)

    def test_requests_are_counted_by_route_template_and_status_class(self) -> None:
        self.client.get("/health/live")
        self.client.get("/api/v1/definitely-missing")
        text = self.client.get("/metrics").text
        self.assertIn('beework_http_requests_total{method="GET",route="/health/live",status_class="2xx"}', text)
        self.assertIn('route="unmatched",status_class="4xx"', text)  # a raw path never becomes a label
        self.assertNotIn("definitely-missing", text)
        self.assertIn("beework_http_request_duration_seconds_bucket", text)

    def test_every_response_carries_a_request_id_and_a_valid_incoming_one_is_kept(self) -> None:
        generated = self.client.get("/health/live").headers["x-request-id"]
        self.assertEqual(len(generated), 32)
        kept = self.client.get("/health/live", headers={"X-Request-ID": "trace-abc-12345"}).headers["x-request-id"]
        self.assertEqual(kept, "trace-abc-12345")
        replaced = self.client.get("/health/live", headers={"X-Request-ID": "bad id\twith spaces"}).headers["x-request-id"]
        self.assertNotEqual(replaced, "bad id\twith spaces")

    def test_the_queue_gauges_are_collected_at_scrape_time(self) -> None:
        with self.session_factory.begin() as db:
            job = enqueue(db, "t123.noop", {})
            job.run_after = datetime.now(UTC) - timedelta(seconds=90)
        text = self.client.get("/metrics").text
        self.assertRegex(text, r'beework_queue_jobs\{status="queued"\} [1-9]')
        age = float(lines(text)["beework_queue_oldest_ready_age_seconds"].split(" ")[1])
        self.assertGreaterEqual(age, 89)

    def test_the_endpoint_can_be_switched_off_or_protected_with_a_token(self) -> None:
        settings.metrics_token = "scrape-secret"
        self.assertEqual(self.client.get("/metrics").status_code, 401)
        self.assertEqual(self.client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code, 401)
        self.assertEqual(self.client.get("/metrics", headers={"Authorization": "Bearer scrape-secret"}).status_code, 200)
        settings.metrics_enabled = False
        self.assertEqual(self.client.get("/metrics", headers={"Authorization": "Bearer scrape-secret"}).status_code, 404)

    def test_the_metrics_text_never_contains_credentials_or_message_content(self) -> None:
        self.client.get("/health/live", headers={"Authorization": f"Bearer {SENTINEL_KEY}"})
        text = self.client.get("/metrics").text
        self.assertNotIn(SENTINEL_KEY, text)


class WorkerMetricTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        disable_external_integrations()
        cls.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        cls.session_factory = sessionmaker(bind=cls.engine, expire_on_commit=False)
        Base.metadata.create_all(cls.engine)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def run_job(self, kind: str) -> None:
        with self.session_factory.begin() as db:
            enqueue(db, kind, {})
        with self.session_factory.begin() as db:
            ids = [job.id for job in claim_jobs(db, "w1", limit=5) if job.kind == kind]
        for job_id in ids:
            with self.session_factory() as db:
                execute_job(db, job_id)

    def test_job_outcomes_and_durations_are_recorded_by_kind(self) -> None:
        @job_handler("t123.ok")
        def ok(_db, _payload) -> None:
            return None

        @job_handler("t123.bad")
        def bad(_db, _payload) -> None:
            raise RuntimeError("boom")

        self.run_job("t123.ok")
        self.run_job("t123.bad")
        text = metrics.render()
        self.assertIn('beework_worker_jobs_total{kind="t123.ok",outcome="succeeded"} 1.0', text)
        self.assertIn('beework_worker_jobs_total{kind="t123.bad",outcome="failed"} 1.0', text)
        self.assertIn('beework_worker_job_duration_seconds_count{kind="t123.ok"} 1', text)

    def test_the_worker_serves_its_own_metrics_and_zero_turns_it_off(self) -> None:
        self.assertIsNone(start_metrics_server(0))
        metrics.BUILD_INFO.set(1.0, service="t123worker")
        server = ThreadingHTTPServer(("127.0.0.1", 0), _MetricsHandler)  # an ephemeral port, so parallel runs cannot clash
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        self.assertIn('beework_process_start_time_seconds{service="t123worker"} 1.0', httpx.get(f"{base}/metrics").text)
        for _ in range(10):
            missing = httpx.get(f"{base}/other")
            self.assertEqual(missing.status_code, 404)
            self.assertEqual(missing.headers["Content-Length"], "0")
            self.assertEqual(missing.content, b"")
        previous_token = settings.metrics_token
        self.addCleanup(setattr, settings, "metrics_token", previous_token)
        settings.metrics_token = "t182-metrics-probe"
        for _ in range(10):
            denied = httpx.get(f"{base}/metrics")
            self.assertEqual(denied.status_code, 401)
            self.assertEqual(denied.headers["Content-Length"], "0")
            self.assertEqual(denied.content, b"")


class LogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.stream = io.StringIO()
        root = logging.getLogger()
        self.saved = list(root.handlers), root.level
        logging_setup.configure_logging("INFO", self.stream)
        self.addCleanup(self.restore)
        self.log = logging.getLogger("t123.test")

    def restore(self) -> None:
        root = logging.getLogger()
        root.handlers[:] = self.saved[0]
        root.setLevel(self.saved[1])
        logging_setup.clear_context()

    def records(self) -> list[dict]:
        return [json.loads(line) for line in self.stream.getvalue().splitlines() if line]

    def test_every_line_is_json_with_the_four_fixed_context_fields(self) -> None:
        logging_setup.start_context("req-12345678")
        logging_setup.bind(tenant_id="tenant-1", run_id="run-1", trace_id="trace-1")
        self.log.info("hello")
        logging_setup.clear_context()
        self.log.info("outside a request")
        first, second = self.records()
        self.assertEqual(
            (first["request_id"], first["tenant_id"], first["run_id"], first["trace_id"]), ("req-12345678", "tenant-1", "run-1", "trace-1")
        )
        self.assertEqual((second["request_id"], second["tenant_id"], second["run_id"], second["trace_id"]), (None, None, None, None))
        self.assertEqual((first["level"], first["logger"], first["message"]), ("INFO", "t123.test", "hello"))

    def test_secrets_in_messages_arguments_and_urls_are_removed(self) -> None:
        self.log.info("calling with Authorization: Bearer %s", SENTINEL_KEY)
        self.log.info("key=%s", SENTINEL_KEY)
        self.log.info("GET /api/v1/files/download?token=abc.def123456&x=1 200")
        self.log.warning("stored bw1.%s.gAAAAABabcdefghijklmnopqrstuvwxyz0123456789=", "a" * 32)
        self.log.info("login password=hunter2hunter2 ok")
        jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop"
        self.log.info("cookie %s", jwt)
        output = self.stream.getvalue()
        for leaked in (SENTINEL_KEY, "abc.def123456", "hunter2hunter2", "gAAAAAB", jwt):
            self.assertNotIn(leaked, output)
        self.assertIn("x=1", output)  # unrelated text survives

    def test_fields_that_hold_content_or_credentials_are_dropped_whatever_they_contain(self) -> None:
        self.log.info(
            "run finished",
            extra={"message_body": SENTINEL_BODY, "prompt": SENTINEL_BODY, "api_key": SENTINEL_KEY, "authorization": "x", "status": 200},
        )
        output = self.stream.getvalue()
        self.assertNotIn(SENTINEL_BODY, output)
        self.assertNotIn(SENTINEL_KEY, output)
        record = self.records()[0]
        self.assertEqual(record["status"], 200)  # ordinary fields stay
        self.assertEqual(record["prompt"], "[redacted]")

    def test_tracebacks_are_redacted_too(self) -> None:
        try:
            raise RuntimeError(f"upstream said Authorization: Bearer {SENTINEL_KEY}")
        except RuntimeError:
            self.log.exception("failed")
        output = self.stream.getvalue()
        self.assertNotIn(SENTINEL_KEY, output)
        self.assertIn("RuntimeError", self.records()[0]["exception"])

    def test_the_access_line_has_the_route_template_not_the_raw_path(self) -> None:
        client = TestClient(app)
        client.get("/api/v1/nothing-here-12345")
        request_lines = [r for r in self.records() if r["logger"] == "zhideck.main"]  # the platform's own line, not the test client's
        self.assertTrue(request_lines)
        self.assertNotIn("nothing-here-12345", json.dumps(request_lines))
        self.assertEqual(request_lines[0]["route"], "unmatched")
        self.assertEqual(request_lines[0]["status"], 404)
        self.assertIsNotNone(request_lines[0]["request_id"])


class HealthProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        disable_external_integrations()
        cls.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        cls.session_factory = sessionmaker(bind=cls.engine, expire_on_commit=False)
        Base.metadata.create_all(cls.engine)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def setUp(self) -> None:
        with self.session_factory.begin() as db:
            db.execute(HealthProbe.__table__.delete())

    def test_a_probe_run_stores_ok_latency_and_only_the_error_class(self) -> None:
        def boom(_db) -> None:
            raise RuntimeError(f"cannot reach http://secret-host/{SENTINEL_KEY}")

        with mock.patch.object(health_probe, "probes", return_value=[("postgres", health_probe._postgres), ("valkey", boom)]):
            with self.session_factory() as db:
                health_probe.run_probes(db)
        with self.session_factory() as db:
            rows = {row.name: row for row in db.scalars(select(HealthProbe))}
        self.assertTrue(rows["postgres"].ok)
        self.assertFalse(rows["valkey"].ok)
        self.assertEqual(rows["valkey"].detail, "RuntimeError")
        self.assertNotIn(SENTINEL_KEY, str(rows["valkey"].detail))
        self.assertEqual(rows["valkey"].region, settings.region)
        self.assertIn('beework_probe_up{check="valkey"} 0.0', metrics.render())

    def test_unconfigured_dependencies_are_not_probed(self) -> None:
        names = [name for name, _ in health_probe.probes()]
        self.assertEqual(names[:2], ["postgres", "valkey"])
        self.assertNotIn("gateway", names)  # the test setup has no gateway configured

    def test_availability_is_the_share_of_ok_probes_and_old_rows_are_pruned(self) -> None:
        now = datetime.now(UTC)
        with self.session_factory.begin() as db:
            for index, ok in enumerate([True, True, True, False]):
                db.add(HealthProbe(region=settings.region, name="postgres", ok=ok, latency_ms=3, checked_at=now - timedelta(minutes=index)))
            db.add(HealthProbe(region=settings.region, name="postgres", ok=False, latency_ms=3, checked_at=now - timedelta(days=40)))
        with self.session_factory() as db:
            self.assertEqual(health_probe.availability(db, "postgres", since=now - timedelta(days=1)), 0.75)
            self.assertIsNone(health_probe.availability(db, "gateway", since=now - timedelta(days=1)))
            with mock.patch.object(health_probe, "probes", return_value=[]):
                health_probe.run_probes(db, now=now)
            self.assertEqual(db.scalar(select(func.count()).select_from(HealthProbe)), 4)  # the 40-day-old row is gone

    def test_the_job_is_registered_and_scheduled_every_five_minutes(self) -> None:
        from zhideck.worker.queue import HANDLERS
        from zhideck.worker.scheduler import enqueue_scheduled_jobs

        self.assertIn("probe.run", HANDLERS)
        with self.session_factory.begin() as db:
            enqueue_scheduled_jobs(db)
        with self.session_factory() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(Job).where(Job.kind == "probe.run")), 1)


@unittest.skipUnless((Path(__file__).resolve().parents[2] / "config" / "prometheus").is_dir(), "config/ is not mounted in this environment")
class MonitoringConfigTests(unittest.TestCase):
    """The rules and the dashboard reference metric names as strings: a renamed metric must not silently break them."""

    ROOT = Path(__file__).resolve().parents[2] / "config"

    def defined_names(self) -> set[str]:
        names: set[str] = set()
        for metric in metrics._REGISTRY:
            names.add(metric.name)
            if metric.kind == "histogram":
                names |= {f"{metric.name}_{suffix}" for suffix in ("bucket", "sum", "count")}
        return names

    def referenced(self, text: str) -> set[str]:
        return set(re.findall(r"\bbeework_[a-z_]+", text))

    def test_alert_and_slo_rules_parse_and_only_use_defined_metrics(self) -> None:
        recorded: set[str] = set()
        documents = []
        for name in ("alerts.yml", "slo.yml"):
            text = (self.ROOT / "prometheus" / name).read_text()
            document = yaml.safe_load(text)
            documents.append((name, text, document))
            recorded |= {rule["record"] for group in document["groups"] for rule in group["rules"] if "record" in rule}
        for name, text, document in documents:
            self.assertTrue(document["groups"], name)
            for group in document["groups"]:
                for rule in group["rules"]:
                    self.assertIn("expr", rule)
                    if "alert" in rule:
                        self.assertIn(rule["labels"]["severity"], {"warning", "critical"})
                        self.assertTrue(rule["annotations"]["summary"])
            unknown = {n for n in self.referenced(text) if n not in self.defined_names() and n.replace("_", ":", 1) not in recorded}
            self.assertEqual(unknown, set(), f"{name} references metrics BeeWork does not export")

    def test_the_required_alerts_exist(self) -> None:
        text = (self.ROOT / "prometheus" / "alerts.yml").read_text()
        for needed in ("BeeWorkApi5xxRatioHigh", "BeeWorkQueueBacklog", "BeeWorkDependencyProbeFailing", "BeeWorkDependencyErrorRateHigh", "BeeWorkCertificateExpiresSoon"):
            self.assertIn(f"alert: {needed}", text)

    def test_the_dashboard_is_valid_json_and_queries_defined_metrics(self) -> None:
        dashboard = json.loads((self.ROOT / "grafana" / "dashboards" / "beework.json").read_text())
        self.assertGreaterEqual(len(dashboard["panels"]), 10)
        recorded = {"beework:http_error_ratio:rate5m", "beework:availability:30d"}
        for panel in dashboard["panels"]:
            for target in panel["targets"]:
                for name in self.referenced(target["expr"]):
                    self.assertIn(name, self.defined_names(), f"panel {panel['title']!r}")
        queries = " ".join(t["expr"] for p in dashboard["panels"] for t in p["targets"])
        for name in recorded:
            self.assertIn(name, queries)


if __name__ == "__main__":
    unittest.main()

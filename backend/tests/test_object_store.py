import shutil
import socketserver
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from uuid import uuid4

import test_knowledge_documents as _documents
from test_knowledge_documents import MARKDOWN
from zhideck import file_store, malware, object_store
from zhideck.config import settings

_DocumentHarness = _documents.DocumentTests.__bases__[0]  # the module deletes its own name so only concrete tests are collected

EICAR = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


class _FakeClamd(socketserver.ThreadingTCPServer):
    """Speaks just enough clamd (zINSTREAM) to tell EICAR from anything else."""

    allow_reuse_address = True
    daemon_threads = True

    class Handler(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            assert self.rfile.read(10) == b"zINSTREAM\0"
            data = b""
            while True:
                (size,) = struct.unpack("!I", self.rfile.read(4))
                if size == 0:
                    break
                data += self.rfile.read(size)
            reply = b"stream: Eicar-Test-Signature FOUND\0" if b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE" in data else b"stream: OK\0"
            self.wfile.write(reply)

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), self.Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def port(self) -> int:
        return self.server_address[1]


class KeyTests(unittest.TestCase):
    def test_keys_start_with_the_tenant_and_reject_unsafe_parts(self) -> None:
        tenant, other = uuid4(), uuid4()
        key = object_store.tenant_key(tenant, "knowledge", uuid4(), uuid4())
        self.assertTrue(key.startswith(f"tenants/{tenant}/knowledge/"))
        self.assertEqual(object_store.key_tenant(key), tenant)
        object_store.assert_tenant_key(key, tenant)
        with self.assertRaises(PermissionError):
            object_store.assert_tenant_key(key, other)
        for bad in ("..", "a/b", "", "x" * 65, "a b"):
            with self.assertRaises(ValueError):
                object_store.tenant_key(tenant, "knowledge", bad)

    def test_the_older_key_layouts_still_resolve_to_their_tenant(self) -> None:
        tenant, other = uuid4(), uuid4()
        for key in (f"{tenant}/{uuid4()}/{uuid4()}", f"skills/{tenant}/{uuid4()}/v1"):
            self.assertEqual(object_store.key_tenant(key), tenant)
            with self.assertRaises(PermissionError):
                object_store.assert_tenant_key(key, other)
        self.assertIsNone(object_store.key_tenant("../etc/passwd"))


class _StoreHarness(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.mkdtemp()
        self._saved = (settings.file_storage_dir, settings.object_store)
        settings.file_storage_dir, settings.object_store = self.dir, "local"

    def tearDown(self) -> None:
        settings.file_storage_dir, settings.object_store = self._saved
        shutil.rmtree(self.dir, ignore_errors=True)


class LocalStoreTests(_StoreHarness):
    def test_round_trip_and_path_escape(self) -> None:
        tenant = uuid4()
        key = object_store.tenant_key(tenant, "knowledge", uuid4(), uuid4())
        file_store.save(key, b"hello")
        self.assertTrue(file_store.exists(key))
        self.assertEqual(file_store.read(key), b"hello")
        file_store.delete(key)
        self.assertFalse(file_store.exists(key))
        with self.assertRaises(ValueError):
            file_store.read("../../etc/passwd")

    def test_local_write_errors_are_normalized_and_partial_files_are_removed(self) -> None:
        store = object_store.LocalStore(self.dir)
        key = object_store.tenant_key(uuid4(), "knowledge", uuid4(), uuid4())
        with mock.patch("pathlib.Path.write_bytes", side_effect=OSError("disk full")):
            with self.assertRaises(object_store.ObjectStoreError):
                store.save(key, b"data")
        self.assertFalse((Path(self.dir) / f"{key}.part").exists())

    def test_signed_urls_are_tenant_bound_and_expire(self) -> None:
        tenant, other = uuid4(), uuid4()
        key = object_store.tenant_key(tenant, "knowledge", uuid4(), uuid4())
        file_store.save(key, b"secret")
        url = object_store.signed_url_for(key, tenant, "报告.txt")
        self.assertTrue(url.startswith("/api/v1/files/download?token="))
        with self.assertRaises(PermissionError):
            object_store.signed_url_for(key, other, "x.txt")  # another tenant can never get a link
        token = url.split("token=", 1)[1]
        self.assertEqual(object_store.read_token(token), (key, "报告.txt"))
        body, _, signature = token.partition(".")
        self.assertIsNone(object_store.read_token(body + "." + signature[:-2] + "AA"))  # tampered
        forged = object_store.make_token(object_store.tenant_key(other, "knowledge", "a", "b"), int(time.time()) + 60, "x")
        self.assertIsNotNone(object_store.read_token(forged))  # a valid token for ANOTHER key is still just that key
        self.assertIsNone(object_store.read_token(object_store.make_token(key, int(time.time()) - 1, "x")))  # expired
        self.assertIsNone(object_store.read_token("garbage"))
        self.assertIsNone(object_store.read_token("abc.é"))  # non-ASCII signature must not raise


class S3StoreTests(_StoreHarness):
    def test_s3_store_talks_to_the_bucket_with_the_tenant_key(self) -> None:
        client = mock.MagicMock()
        client.get_object.return_value = {"Body": mock.Mock(read=lambda: b"data")}
        client.generate_presigned_url.return_value = "https://bucket.example/signed"
        store = object_store.S3Store()
        store._client = client
        with mock.patch.object(settings, "s3_bucket", "beework-test"):
            store.save("tenants/x/a", b"data")
            self.assertEqual(store.read("tenants/x/a"), b"data")
            store.delete("tenants/x/a")
            self.assertEqual(store.signed_url("tenants/x/a", 60, "名.txt"), "https://bucket.example/signed")
        client.put_object.assert_called_once_with(Bucket="beework-test", Key="tenants/x/a", Body=b"data")
        client.delete_object.assert_called_once_with(Bucket="beework-test", Key="tenants/x/a")
        params = client.generate_presigned_url.call_args.kwargs
        self.assertEqual(params["ExpiresIn"], 60)
        self.assertIn("attachment", params["Params"]["ResponseContentDisposition"])

    def test_s3_write_errors_are_normalized(self) -> None:
        from botocore.exceptions import ClientError

        client = mock.MagicMock()
        client.put_object.side_effect = ClientError(
            {"Error": {"Code": "AccessDenied", "Message": "denied"}}, "PutObject",
        )
        store = object_store.S3Store()
        store._client = client
        with self.assertRaises(object_store.ObjectStoreError):
            store.save("tenants/x/portal_attachments/a/b", b"data")

    def test_a_real_boto3_client_signs_a_time_limited_link_and_builds_the_right_requests(self) -> None:
        from botocore.stub import Stubber

        with mock.patch.multiple(settings, s3_bucket="beework-test", s3_region="cn-beijing", s3_access_key="AKIDTESTONLY",
                                 s3_secret_key="test-only-secret", s3_endpoint_url="https://oss-cn-beijing.example.com"):
            store = object_store.S3Store()
            url = store.signed_url("tenants/t/knowledge/a/b", 120, "报告.pdf")
            self.assertTrue(url.startswith("https://beework-test.oss-cn-beijing.example.com/tenants/t/knowledge/a/b?"), url)
            for part in ("X-Amz-Signature=", "X-Amz-Expires=120", "response-content-disposition="):
                self.assertIn(part, url)
            self.assertNotIn("test-only-secret", url)
            with Stubber(store._s3()) as stub:
                stub.add_response("put_object", {}, {"Bucket": "beework-test", "Key": "k", "Body": b"x"})
                stub.add_client_error("head_object", service_error_code="404", http_status_code=404)
                store.save("k", b"x")
                self.assertFalse(store.exists("k"))
                stub.assert_no_pending_responses()

    def test_an_unknown_store_name_is_refused(self) -> None:
        settings.object_store = "tape"
        with self.assertRaises(object_store.ObjectStoreError):
            object_store.get_store()


class ScannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.server = _FakeClamd()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.scanner = malware.ClamdScanner("127.0.0.1", self.server.port)

    def test_eicar_is_infected_and_ordinary_data_is_clean(self) -> None:
        result = self.scanner.scan(EICAR)
        self.assertEqual((result.status, result.signature), ("infected", "Eicar-Test-Signature"))
        self.assertEqual(self.scanner.scan(b"hello" * 100000).status, "clean")  # several chunks

    def test_an_unreachable_scanner_follows_the_configured_policy(self) -> None:
        dead = malware.ClamdScanner("127.0.0.1", 1, timeout=1)
        with mock.patch.object(settings, "scan_unavailable", "skip"):
            self.assertEqual(malware.scan(b"x", dead).status, "skipped")
        with mock.patch.object(settings, "scan_unavailable", "block"), self.assertRaises(malware.ScannerUnavailable):
            malware.scan(b"x", dead)

    def test_no_scanner_means_skipped(self) -> None:
        with mock.patch.object(settings, "malware_scanner", "off"):
            self.assertEqual(malware.scan(EICAR).status, "skipped")


class InfectedUploadTests(_DocumentHarness):
    def setUp(self) -> None:
        super().setUp()
        self.clamd = _FakeClamd()
        self.addCleanup(self.clamd.server_close)
        self.addCleanup(self.clamd.shutdown)
        patches = (
            mock.patch.object(settings, "malware_scanner", "clamav"), mock.patch.object(settings, "clamd_host", "127.0.0.1"),
            mock.patch.object(settings, "clamd_port", self.clamd.port),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_an_infected_file_is_quarantined_and_never_reaches_the_engine(self) -> None:
        headers = self.login("admin@example.com")
        kb_id = self.kb(headers)
        body = self.upload(headers, kb_id, "bad.txt", EICAR).json()
        self.assertEqual(body["scan_status"], "scanning")
        self.drain()
        doc = self.client.get(f"/api/v1/knowledge-bases/{kb_id}/documents/{body['id']}", headers=headers).json()
        self.assertEqual((doc["status"], doc["scan_status"], doc["can_download"]), ("failed", "infected", False))
        self.assertIn("病毒", doc["error_message"])
        self.assertEqual(self.engine_documents(), [])
        download = self.client.get(f"/api/v1/knowledge-bases/{kb_id}/documents/{body['id']}/download", headers=headers)
        self.assertEqual((download.status_code, download.json()["code"]), (409, "knowledge.quarantined"))
        link = self.client.get(f"/api/v1/knowledge-bases/{kb_id}/documents/{body['id']}/download-link", headers=headers)
        self.assertEqual(link.status_code, 409)
        # Re-indexing a quarantined file does not let it through either.
        self.client.post(f"/api/v1/knowledge-bases/{kb_id}/documents/{body['id']}/reindex", headers=headers)
        self.drain()
        self.assertEqual(self.engine_documents(), [])

    def test_a_clean_file_is_indexed_and_gets_a_signed_link_that_only_its_tenant_can_use(self) -> None:
        headers = self.login("admin@example.com")
        kb_id = self.kb(headers)
        body = self.upload(headers, kb_id, "ok.md", MARKDOWN).json()
        self.drain()
        doc = self.client.get(f"/api/v1/knowledge-bases/{kb_id}/documents/{body['id']}", headers=headers).json()
        self.assertEqual((doc["status"], doc["scan_status"], doc["can_download"]), ("indexed", "clean", True))
        link = self.client.get(f"/api/v1/knowledge-bases/{kb_id}/documents/{body['id']}/download-link", headers=headers)
        self.assertEqual(link.status_code, 200, link.text)
        fetched = self.client.get(link.json()["url"])  # the token is the credential: no session needed
        self.assertEqual((fetched.status_code, fetched.content), (200, MARKDOWN))
        self.assertEqual(fetched.headers["content-security-policy"], "sandbox")
        self.assertEqual(self.client.get("/api/v1/files/download?token=bad").status_code, 403)

    def test_a_blocked_scanner_keeps_the_file_waiting_instead_of_letting_it_through(self) -> None:
        headers = self.login("admin@example.com")
        kb_id = self.kb(headers)
        body = self.upload(headers, kb_id, "wait.md", MARKDOWN).json()
        with mock.patch.object(settings, "clamd_port", 1), mock.patch.object(settings, "scan_unavailable", "block"):
            self.worker()
        self.assertEqual(self.doc(body["id"]).scan_status, "scanning")
        self.assertEqual(self.engine_documents(), [])
        self.drain()  # the scanner is back: the retry completes
        self.assertEqual((self.doc(body["id"]).status, self.doc(body["id"]).scan_status), ("indexed", "clean"))


del _DocumentHarness, _documents

if __name__ == "__main__":
    unittest.main()

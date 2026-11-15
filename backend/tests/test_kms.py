"""T-120: envelope encryption — key providers, per-tenant data keys, the legacy format, re-encryption and rotation."""

import base64
import json
import logging
import unittest
from unittest import mock
from uuid import uuid4

import httpx
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import beework.main  # noqa: F401  (loads the app first: the modules import each other)
from beework import key_rotation, kms, model_secrets
from beework.config import settings
from beework.models import Base
from beework.models.channels import ChannelInstance
from beework.models.kms import DataKey
from beework.models.webhooks import WebhookEndpoint

PLAINTEXT = "sk-live-very-secret-1234"


def legacy_token(value: str) -> str:
    """What the code wrote before T-120: a bare Fernet token under MODEL_CREDENTIALS_SECRET."""
    return model_secrets._legacy().encrypt(value.encode()).decode()


class _Db(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        saved = (settings.kms_provider, settings.kms_local_keys)
        self.addCleanup(lambda: (setattr(settings, "kms_provider", saved[0]), setattr(settings, "kms_local_keys", saved[1]), model_secrets.forget_cached_keys()))
        settings.kms_provider, settings.kms_local_keys = "local", ""
        model_secrets.forget_cached_keys()

    def endpoint(self, db, tenant, secret: str, *, legacy: bool = False) -> WebhookEndpoint:
        row = WebhookEndpoint(tenant_id=tenant, url="https://h.example.com", events=[], secret_encrypted="", secret_last4="")
        db.add(row)
        row.secret_encrypted = legacy_token(secret) if legacy else model_secrets.seal(row, secret)
        db.flush()
        return row


class ProviderTests(unittest.TestCase):
    def test_local_wrap_unwrap_and_the_wrong_master_key_fails_without_leaking(self) -> None:
        provider = kms.LocalProvider("1:alpha-master-secret")
        dek = Fernet.generate_key()
        wrapped = provider.encrypt_dek(dek)
        self.assertTrue(wrapped.startswith("local:1:"))
        self.assertEqual(provider.decrypt_dek(wrapped), dek)
        with self.assertRaises(kms.KmsError) as caught:
            kms.LocalProvider("1:another-master-secret").decrypt_dek(wrapped)
        self.assertNotIn(dek.decode(), str(caught.exception))
        self.assertNotIn("alpha", str(caught.exception))
        with self.assertRaises(kms.KmsError):
            kms.LocalProvider("1:alpha-master-secret").decrypt_dek("local:7:" + wrapped.split(":", 2)[2])  # unknown version

    def test_a_new_master_version_wraps_new_keys_and_old_wrapped_keys_still_open(self) -> None:
        old = kms.LocalProvider("1:old")
        dek = Fernet.generate_key()
        wrapped_old = old.encrypt_dek(dek)
        both = kms.LocalProvider("2:new,1:old")
        self.assertEqual((both.current_version(), both.version_of(wrapped_old)), ("2", "1"))
        self.assertEqual(both.decrypt_dek(wrapped_old), dek)
        rewrapped = both.rewrap(wrapped_old)
        self.assertEqual(both.version_of(rewrapped), "2")
        self.assertEqual(kms.LocalProvider("2:new").decrypt_dek(rewrapped), dek)  # the old secret is no longer needed

    def test_a_malformed_key_list_is_refused(self) -> None:
        with self.assertRaises(kms.KmsError):
            kms.LocalProvider("not-a-version")

    def test_vault_transit_calls_the_documented_endpoints(self) -> None:
        calls: list[tuple[str, str, dict]] = []
        state = {"version": 1}

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content or b"{}")
            calls.append((request.method, request.url.path, body))
            self.assertEqual(request.headers["X-Vault-Token"], "test-token")
            path = request.url.path
            if path.endswith("/encrypt/beework") or path.endswith("/encrypt/customer-key"):
                return httpx.Response(200, json={"data": {"ciphertext": f"vault:v{state['version']}:" + body["plaintext"][::-1]}})
            if "/decrypt/" in path:
                return httpx.Response(200, json={"data": {"plaintext": body["ciphertext"].split(":", 2)[2][::-1]}})
            if "/rewrap/" in path:
                return httpx.Response(200, json={"data": {"ciphertext": f"vault:v{state['version']}:" + body["ciphertext"].split(":", 2)[2]}})
            if path.endswith("/rotate"):
                state["version"] += 1
                return httpx.Response(200, json={"data": {}})
            if path.endswith("/keys/beework"):
                return httpx.Response(200, json={"data": {"latest_version": state["version"]}})
            return httpx.Response(404)

        with mock.patch.multiple(settings, vault_addr="https://vault.example.com", vault_token="test-token", vault_transit_key="beework"):
            provider = kms.VaultTransitProvider(httpx.Client(transport=httpx.MockTransport(handler)))
            dek = Fernet.generate_key()
            wrapped = provider.encrypt_dek(dek)
            self.assertEqual((wrapped[:9], provider.version_of(wrapped)), ("vault:v1:", "v1"))
            self.assertEqual(provider.decrypt_dek(wrapped), dek)
            self.assertEqual(provider.rotate(), "v2")
            self.assertEqual(provider.version_of(provider.rewrap(wrapped)), "v2")
            provider.encrypt_dek(dek, key_ref="customer-key")  # a customer-owned key is just another transit key name
            self.assertIn("/v1/transit/encrypt/customer-key", [path for _, path, _ in calls])

    def test_vault_errors_carry_no_secret(self) -> None:
        transport = httpx.MockTransport(lambda request: httpx.Response(403, json={"errors": ["permission denied test-token"]}))
        with mock.patch.multiple(settings, vault_addr="https://vault.example.com", vault_token="test-token"):
            provider = kms.VaultTransitProvider(httpx.Client(transport=transport))
            with self.assertRaises(kms.KmsError) as caught:
                provider.encrypt_dek(b"x" * 32)
        self.assertEqual(str(caught.exception), "vault returned 403")
        with mock.patch.multiple(settings, vault_addr="", vault_token=""), self.assertRaises(kms.KmsError):
            kms.VaultTransitProvider()


class EnvelopeTests(_Db):
    def test_each_tenant_gets_its_own_data_key_and_the_format_names_it(self) -> None:
        a, b = uuid4(), uuid4()
        with self.session_factory.begin() as db:
            one = model_secrets.encrypt_secret(db, PLAINTEXT, a)
            two = model_secrets.encrypt_secret(db, PLAINTEXT, b)
            platform = model_secrets.encrypt_secret(db, PLAINTEXT)
            self.assertTrue(one.startswith("bw1.") and two.startswith("bw1."))
            self.assertEqual({k.scope for k in db.scalars(select(DataKey))}, {str(a), str(b), "platform"})
            self.assertNotEqual(one.split(".")[1], two.split(".")[1])
            self.assertNotIn(PLAINTEXT, one + two + platform)
            self.assertEqual([model_secrets.decrypt_secret(db, t) for t in (one, two, platform)], [PLAINTEXT] * 3)
            self.assertEqual(model_secrets.encrypt_secret(db, "x", a).split(".")[1], one.split(".")[1])  # the same active key is reused
            for row in db.scalars(select(DataKey)):
                self.assertNotIn(row.wrapped_dek, "")  # stored wrapped only
                self.assertTrue(row.wrapped_dek.startswith("local:"))

    def test_legacy_ciphertext_still_reads_and_is_flagged_for_migration(self) -> None:
        with self.session_factory.begin() as db:
            old = legacy_token(PLAINTEXT)
            self.assertEqual(model_secrets.decrypt_secret(db, old), PLAINTEXT)
            self.assertTrue(model_secrets.needs_reencryption(db, old))
            fresh = model_secrets.encrypt_secret(db, PLAINTEXT, uuid4())
            self.assertFalse(model_secrets.needs_reencryption(db, fresh))

    def test_a_wrong_key_or_a_damaged_token_fails_with_a_message_that_leaks_nothing(self) -> None:
        tenant = uuid4()
        with self.session_factory.begin() as db:
            token = model_secrets.encrypt_secret(db, PLAINTEXT, tenant)
            for bad in (token[:-6] + "AAAAAA", "bw1." + uuid4().hex + ".abc", "bw1.not-a-uuid.abc", "garbage"):
                with self.assertRaises(ValueError) as caught:
                    model_secrets.decrypt_secret(db, bad)
                self.assertNotIn(PLAINTEXT, str(caught.exception))
                self.assertNotIn(token, str(caught.exception))
            # The master key changed without re-wrapping: the data key cannot be opened, and nothing says why.
            model_secrets.forget_cached_keys()
            with mock.patch.object(settings, "kms_local_keys", "5:some-other-master"), self.assertRaises(ValueError) as caught:
                model_secrets.decrypt_secret(db, token)
            self.assertNotIn("some-other-master", str(caught.exception))

    def test_nothing_secret_reaches_the_logs(self) -> None:
        with self.assertLogs(level="DEBUG") as logs, self.session_factory() as db:
            logging.getLogger("beework.test").debug("start")
            tenant = uuid4()
            row = self.endpoint(db, tenant, PLAINTEXT, legacy=True)
            key_rotation.reencrypt_job(db, {})  # commits by itself, like every job handler
            key_rotation.rotate_master(db)
            token = row.secret_encrypted
        joined = "\n".join(logs.output)
        self.assertNotIn(PLAINTEXT, joined)
        self.assertNotIn(token, joined)
        with self.session_factory() as db:
            for data_key in db.scalars(select(DataKey)):
                self.assertNotIn(data_key.wrapped_dek, joined)


class MigrationTests(_Db):
    def test_the_migration_job_moves_old_ciphertext_in_batches_and_is_idempotent(self) -> None:
        tenant = uuid4()
        with self.session_factory.begin() as db:
            rows = [self.endpoint(db, tenant, f"whsec_{i}", legacy=True).id for i in range(5)]
            channel = ChannelInstance(tenant_id=tenant, assistant_id=uuid4(), type="website", name="c", environment="production", config={}, secret_config={"k": legacy_token("channel-secret")}, site_key="bw_site_x", experience={}, component_ids=[], created_by="t", allowed_origins=[])
            db.add(channel)
            db.flush()
            self.assertEqual(key_rotation.pending_count(db), 6)
        with mock.patch.object(key_rotation, "BATCH", 2):
            moved = []
            for _ in range(5):  # the job stops after a batch and queues itself again; here we just run it repeatedly
                with self.session_factory.begin() as db:
                    changed = key_rotation._batch(db, 2)
                    moved.append(changed)
                if changed == 0:
                    break
        self.assertEqual(moved, [2, 2, 2, 0])  # interrupted and resumed: every secret moved exactly once
        with self.session_factory() as db:
            self.assertEqual(key_rotation.pending_count(db), 0)
            for i, row_id in enumerate(rows):
                row = db.get(WebhookEndpoint, row_id)
                self.assertTrue(row.secret_encrypted.startswith("bw1."))
                self.assertEqual(model_secrets.unseal(row, row.secret_encrypted), f"whsec_{i}")
            channel = db.scalar(select(ChannelInstance))
            self.assertEqual(model_secrets.decrypt_secret(db, channel.secret_config["k"]), "channel-secret")
        with self.session_factory.begin() as db:
            self.assertEqual(key_rotation._batch(db, 100), 0)  # a second run changes nothing

    def test_a_secret_that_cannot_be_read_is_skipped_not_destroyed(self) -> None:
        tenant = uuid4()
        with self.session_factory.begin() as db:
            row = self.endpoint(db, tenant, "x", legacy=True)
            row.secret_encrypted = "not-decryptable"
        with self.session_factory.begin() as db:
            self.assertEqual(key_rotation._batch(db, 10), 0)
            self.assertEqual(db.scalar(select(WebhookEndpoint)).secret_encrypted, "not-decryptable")

    def test_the_job_queues_a_follow_up_only_when_a_full_batch_was_done(self) -> None:
        tenant = uuid4()
        with self.session_factory.begin() as db:
            for i in range(3):
                self.endpoint(db, tenant, f"s{i}", legacy=True)
        with mock.patch.object(key_rotation, "BATCH", 2), self.session_factory() as db:
            key_rotation.reencrypt_job(db, {})
        from beework.models.jobs import Job

        with self.session_factory() as db:
            self.assertEqual([j.kind for j in db.scalars(select(Job))], ["kms.reencrypt"])


class RotationTests(_Db):
    def test_master_rotation_rewraps_the_data_keys_and_leaves_the_data_alone(self) -> None:
        tenant = uuid4()
        settings.kms_local_keys = "1:first-master"
        with self.session_factory.begin() as db:
            row = self.endpoint(db, tenant, PLAINTEXT)
            before = row.secret_encrypted
        settings.kms_local_keys = "2:second-master,1:first-master"  # the operator adds the new master key
        with self.session_factory.begin() as db:
            self.assertEqual(key_rotation.rotate_master(db), 1)
        with self.session_factory() as db:
            self.assertEqual(db.scalar(select(WebhookEndpoint)).secret_encrypted, before)  # no data was re-encrypted
            self.assertTrue(db.scalar(select(DataKey)).wrapped_dek.startswith("local:2:"))
        settings.kms_local_keys = "2:second-master"  # the old master key can now be retired
        model_secrets.forget_cached_keys()
        with self.session_factory() as db:
            row = db.scalar(select(WebhookEndpoint))
            self.assertEqual(model_secrets.unseal(row, row.secret_encrypted), PLAINTEXT)

    def test_tenant_data_key_rotation_retires_the_old_key_and_the_job_catches_up(self) -> None:
        tenant, other = uuid4(), uuid4()
        with self.session_factory.begin() as db:
            mine = self.endpoint(db, tenant, "mine").id
            theirs = self.endpoint(db, other, "theirs").id
            old_id = db.scalar(select(DataKey).where(DataKey.scope == str(tenant))).id
        with self.session_factory.begin() as db:
            new = key_rotation.rotate_tenant_dek(db, tenant)
            self.assertEqual((new.version, new.status), (2, "active"))
        with self.session_factory() as db:
            self.assertEqual(db.get(DataKey, old_id).status, "retired")  # kept: the old ciphertext must stay readable
            row = db.get(WebhookEndpoint, mine)
            self.assertEqual(model_secrets.unseal(row, row.secret_encrypted), "mine")
            self.assertEqual(key_rotation.pending_count(db), 1)  # only this tenant's secret is behind
        with self.session_factory.begin() as db:
            self.assertEqual(key_rotation._batch(db, 10), 1)
        with self.session_factory() as db:
            row = db.get(WebhookEndpoint, mine)
            self.assertEqual(model_secrets.unseal(row, row.secret_encrypted), "mine")
            self.assertNotIn(old_id.hex, row.secret_encrypted)
            self.assertEqual(key_rotation.pending_count(db), 0)
            other_row = db.get(WebhookEndpoint, theirs)
            self.assertEqual(model_secrets.unseal(other_row, other_row.secret_encrypted), "theirs")

    def test_a_customer_owned_key_reference_is_kept_across_rotations(self) -> None:
        tenant = uuid4()
        with self.session_factory.begin() as db:
            first = key_rotation.rotate_tenant_dek(db, tenant, "customer-key")
            second = key_rotation.rotate_tenant_dek(db, tenant)
            self.assertEqual((first.key_ref, second.key_ref, second.version), ("customer-key", "customer-key", 2))

    def test_at_most_one_active_key_per_scope(self) -> None:
        from sqlalchemy.exc import IntegrityError

        with self.session_factory.begin() as db:
            model_secrets.encrypt_secret(db, "x", None)
        with self.assertRaises(IntegrityError), self.session_factory.begin() as db:
            db.add(DataKey(scope="platform", version=9, wrapped_dek="local:1:x", status="active"))

    def test_the_cache_never_holds_a_key_past_a_rewrap(self) -> None:
        with self.session_factory.begin() as db:
            token = model_secrets.encrypt_secret(db, PLAINTEXT, uuid4())
            model_secrets.decrypt_secret(db, token)
            self.assertTrue(model_secrets._UNWRAPPED)
            key_rotation.rotate_master(db)
            self.assertFalse(model_secrets._UNWRAPPED)
        raw = base64.urlsafe_b64decode(Fernet.generate_key())
        self.assertEqual(len(raw), 32)


if __name__ == "__main__":
    unittest.main()

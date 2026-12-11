"""T-204/BC-02-A: app entries, credential issue / rotate / revoke, per-call binding check (PLAN 3.5).

Each write endpoint: success + audit, validation failure, 403 (no platform admin), cross-tenant / unknown 404.
"""

from datetime import timedelta
from unittest import mock
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

import test_assistants
from zhideck.api import app_registry as registry_api
from zhideck.models import AuditEvent, Tenant, User, utc_now
from zhideck.models.app_registry import AppCredential, RegisteredApp
from zhideck.security import hash_password

PASSWORD = test_assistants.PASSWORD
ADMIN = 'admin@example.com'
VIEWER = 'viewer@example.com'
PLATFORM = 'platform@example.com'
CHANNEL = 'miniapp'


class AppRegistryTests(test_assistants.AssistantTests):
    def setUp(self) -> None:
        super().setUp()
        self.tenant = UUID(self.ids['tenant'])
        self.other = UUID(self.ids['other'])
        with self.session_factory.begin() as db:
            db.add(User(email=PLATFORM, display_name='Platform', password_hash=hash_password(PASSWORD), is_platform_admin=True))

    # -- helpers ----------------------------------------------------------------------------

    def call(self, method: str, path: str, email: str = PLATFORM, body: dict | None = None, params=None):
        headers = self.login(email)
        return self.client.request(method, f'/api/v1{path}', json=body, headers=headers, params=params)

    def make_app(self, key: str = 'partner-renewal', name: str = 'Partner Renewal') -> dict:
        response = self.call('POST', '/platform/apps', body={'app_key': key, 'name': name, 'description': 'demo'})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def issue(self, app_id: str, tenant: UUID | None = None, channel: str = CHANNEL, **extra):
        body = {'tenant_id': str(tenant or self.tenant), 'channel_id': channel, **extra}
        return self.call('POST', f'/platform/apps/{app_id}/credentials', body=body)

    def verify(self, token: str | None, app_id=None, tenant_id=None, channel_id=None):
        self.client.cookies.clear()  # the check is authenticated by the credential alone
        headers = {}
        if token is not None:
            headers['Authorization'] = f'Bearer {token}'
        for name, value in (('X-App-ID', app_id), ('X-App-Tenant-ID', tenant_id), ('X-App-Channel-ID', channel_id)):
            if value is not None:
                headers[name] = str(value)
        return self.client.post('/api/v1/app-calls/verify', headers=headers)

    def good_call(self, token: str, app_id: str, tenant: UUID | None = None, channel: str = CHANNEL):
        return self.verify(token, app_id, tenant or self.tenant, channel)

    def audits(self, action: str, **where) -> list[AuditEvent]:
        with self.session_factory() as db:
            return list(db.scalars(select(AuditEvent).where(
                AuditEvent.action == action, *[getattr(AuditEvent, k) == v for k, v in where.items()],
            )))

    def credential_row(self, credential_id: str) -> AppCredential:
        with self.session_factory() as db:
            return db.get(AppCredential, UUID(credential_id))

    def set_credential(self, credential_id: str, **values) -> None:
        with self.session_factory.begin() as db:
            row = db.get(AppCredential, UUID(credential_id))
            for key, value in values.items():
                setattr(row, key, value)

    # -- app entries ------------------------------------------------------------------------

    def test_create_app_success_and_audit(self) -> None:
        app = self.make_app()
        self.assertEqual((app['status'], app['row_version'], app['app_key']), ('active', 1, 'partner-renewal'))
        events = self.audits('app.created')
        self.assertEqual(len(events), 1)
        self.assertIsNone(events[0].tenant_id)  # a platform-level object: platform trail only
        self.assertEqual(events[0].details['app_key'], 'partner-renewal')

    def test_create_app_validation(self) -> None:
        for body, status in (
            ({'app_key': 'Bad Key', 'name': 'X'}, 422),
            ({'app_key': 'ab', 'name': 'X'}, 422),
            ({'app_key': 'good-key', 'name': '   '}, 400),
            ({'app_key': 'good-key', 'name': 'n' * 81}, 400),
            ({'app_key': 'good-key', 'name': 'X', 'description': 'd' * 501}, 422),
        ):
            response = self.call('POST', '/platform/apps', body=body)
            self.assertEqual(response.status_code, status, (body, response.text))
        self.make_app()
        duplicate_key = self.call('POST', '/platform/apps', body={'app_key': 'partner-renewal', 'name': 'Other name'})
        self.assertEqual((duplicate_key.status_code, duplicate_key.json()['code']), (409, 'app.key_taken'))
        duplicate_name = self.call('POST', '/platform/apps', body={'app_key': 'another', 'name': 'partner renewal'})
        self.assertEqual((duplicate_name.status_code, duplicate_name.json()['code']), (409, 'app.name_taken'))
        self.assertEqual(len(self.audits('app.created')), 1)  # refused writes leave no audit of success

    def test_app_endpoints_require_platform_admin(self) -> None:
        app = self.make_app()
        for email in (ADMIN, VIEWER):
            for method, path, body in (
                ('GET', '/platform/apps', None),
                ('POST', '/platform/apps', {'app_key': 'abc-def', 'name': 'N'}),
                ('GET', f'/platform/apps/{app["id"]}', None),
                ('PUT', f'/platform/apps/{app["id"]}', {'name': 'N', 'row_version': 1}),
                ('POST', f'/platform/apps/{app["id"]}/offline', {}),
                ('GET', f'/platform/apps/{app["id"]}/credentials', None),
                ('POST', f'/platform/apps/{app["id"]}/credentials', {'tenant_id': str(self.tenant), 'channel_id': CHANNEL}),
            ):
                response = self.call(method, path, email, body)
                self.assertEqual(response.status_code, 403, (email, method, path, response.text))
        self.client.cookies.clear()
        self.assertEqual(self.client.get('/api/v1/platform/apps').status_code, 401)

    def test_update_app_row_version_and_offline(self) -> None:
        app = self.make_app()
        updated = self.call('PUT', f'/platform/apps/{app["id"]}', body={'name': 'Renamed', 'description': 'x', 'row_version': 1})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual((updated.json()['name'], updated.json()['row_version']), ('Renamed', 2))
        self.assertEqual(len(self.audits('app.updated')), 1)
        stale = self.call('PUT', f'/platform/apps/{app["id"]}', body={'name': 'Again', 'row_version': 1})
        self.assertEqual((stale.status_code, stale.json()['code']), (409, 'conflict.stale'))
        empty = self.call('PUT', f'/platform/apps/{app["id"]}', body={'name': ' ', 'row_version': 2})
        self.assertEqual(empty.status_code, 400)
        self.assertEqual(self.call('PUT', f'/platform/apps/{uuid4()}', body={'name': 'N', 'row_version': 1}).status_code, 404)
        self.assertEqual(self.call('POST', f'/platform/apps/{app["id"]}/offline', body={}).status_code, 200)
        gone = self.call('PUT', f'/platform/apps/{app["id"]}', body={'name': 'Late', 'row_version': 3})
        self.assertEqual((gone.status_code, gone.json()['code']), (409, 'app.offline'))

    def test_list_apps_pagination_and_filter(self) -> None:
        for index in range(3):
            self.make_app(f'app-{index}', f'App {index}')
        self.call('POST', f'/platform/apps/{self.call("GET", "/platform/apps").json()["items"][0]["id"]}/offline', body={})
        page = self.call('GET', '/platform/apps', params={'limit': 2}).json()
        self.assertEqual((page['total'], len(page['items']), page['limit']), (3, 2, 2))
        self.assertEqual(self.call('GET', '/platform/apps', params={'status': 'offline'}).json()['total'], 1)
        self.assertEqual(self.call('GET', '/platform/apps', params={'offset': 50}).json()['items'], [])
        self.assertEqual(self.call('GET', '/platform/apps', params={'limit': 101}).status_code, 422)
        self.assertEqual(self.call('GET', '/platform/apps', params={'status': 'x'}).status_code, 422)
        self.assertEqual(self.call('GET', f'/platform/apps/{uuid4()}').status_code, 404)

    # -- credential issue -------------------------------------------------------------------

    def test_issue_credential_success_secret_once_and_audit(self) -> None:
        app = self.make_app()
        issued = self.issue(app['id'], name='prod')
        self.assertEqual(issued.status_code, 201, issued.text)
        body = issued.json()
        token = body['credential']
        self.assertTrue(token.startswith('bwa_') and len(token) == 36)
        self.assertEqual((body['status'], body['tenant_id'], body['channel_id']), ('active', str(self.tenant), CHANNEL))
        self.assertNotIn(token, body['masked'])
        # Only the hash is stored; the plaintext is never returned again.
        row = self.credential_row(body['id'])
        self.assertNotEqual(row.key_hash, token)
        listing = self.call('GET', f'/platform/apps/{app["id"]}/credentials')
        self.assertEqual(listing.json()['total'], 1)
        self.assertNotIn(token, listing.text)
        self.assertNotIn(row.key_hash, listing.text)
        self.assertNotIn('credential"', listing.text)
        # Audited in the tenant's trail and in the platform's, without any secret.
        tenant_events = self.audits('app_credential.issued', tenant_id=self.tenant)
        platform_events = self.audits('app_credential.issued', tenant_id=None)
        self.assertEqual((len(tenant_events), len(platform_events)), (1, 1))
        for event in tenant_events + platform_events:
            self.assertNotIn(token, str(event.details))
            self.assertNotIn(row.key_hash, str(event.details))
        self.assertEqual(self.good_call(token, app['id']).status_code, 200)

    def test_issue_credential_validation_and_errors(self) -> None:
        app = self.make_app()
        for body, status in (
            ({'tenant_id': str(self.tenant), 'channel_id': 'bad channel!'}, 422),
            ({'tenant_id': str(self.tenant), 'channel_id': ''}, 422),
            ({'tenant_id': str(self.tenant), 'channel_id': CHANNEL, 'expires_in_days': 0}, 422),
            ({'channel_id': CHANNEL}, 422),
            ({'tenant_id': str(uuid4()), 'channel_id': CHANNEL}, 404),  # unknown tenant
        ):
            response = self.call('POST', f'/platform/apps/{app["id"]}/credentials', body=body)
            self.assertEqual(response.status_code, status, (body, response.text))
        self.assertEqual(self.issue(str(uuid4())).status_code, 404)  # unknown app
        self.assertEqual(self.issue(app['id']).status_code, 201)
        duplicate = self.issue(app['id'])
        self.assertEqual((duplicate.status_code, duplicate.json()['code']), (409, 'app_credential.exists'))
        # The same app may serve another channel, and another tenant, each with its own credential.
        self.assertEqual(self.issue(app['id'], channel='h5').status_code, 201)
        self.assertEqual(self.issue(app['id'], tenant=self.other).status_code, 201)
        self.assertEqual(len(self.audits('app_credential.issued', tenant_id=None)), 3)

    def test_issue_refused_for_unavailable_tenant_and_offline_app(self) -> None:
        app = self.make_app()
        with self.session_factory.begin() as db:
            db.get(Tenant, self.other).status = 'suspended'
        refused = self.issue(app['id'], tenant=self.other)
        self.assertEqual((refused.status_code, refused.json()['code']), (409, 'tenant_unavailable'))
        self.call('POST', f'/platform/apps/{app["id"]}/offline', body={})
        gone = self.issue(app['id'])
        self.assertEqual((gone.status_code, gone.json()['code']), (409, 'app.offline'))

    def test_credential_expiry(self) -> None:
        app = self.make_app()
        body = self.issue(app['id'], expires_in_days=30).json()
        self.assertIsNotNone(body['expires_at'])
        self.assertEqual(self.good_call(body['credential'], app['id']).status_code, 200)
        self.set_credential(body['id'], expires_at=utc_now() - timedelta(minutes=1))
        expired = self.good_call(body['credential'], app['id'])
        self.assertEqual((expired.status_code, expired.json()['code']), (401, 'app_credential.expired'))

    # -- per-call binding (PLAN 3.5) --------------------------------------------------------

    def test_call_requires_matching_app_tenant_channel(self) -> None:
        app = self.make_app()
        other_app = self.make_app('other-app', 'Other App')
        issued = self.issue(app['id']).json()
        token = issued['credential']
        ok = self.good_call(token, app['id'])
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(ok.json(), {
            'app_id': app['id'], 'tenant_id': str(self.tenant), 'channel_id': CHANNEL, 'credential_id': issued['id'],
        })
        cases = {
            'other app': (other_app['id'], self.tenant, CHANNEL, 'app_id'),
            'other tenant': (app['id'], self.other, CHANNEL, 'tenant_id'),  # two-tenant overreach
            'other channel': (app['id'], self.tenant, 'h5', 'channel_id'),
            'garbage app id': ('not-a-uuid', self.tenant, CHANNEL, 'app_id'),
        }
        for label, (app_id, tenant_id, channel_id, _field) in cases.items():
            response = self.verify(token, app_id, tenant_id, channel_id)
            self.assertEqual((response.status_code, response.json()['code']), (403, 'app_credential.binding_mismatch'), label)
        for missing in ({'app_id': None}, {'tenant_id': None}, {'channel_id': None}):
            args = {'app_id': app['id'], 'tenant_id': self.tenant, 'channel_id': CHANNEL, **missing}
            self.assertEqual(self.verify(token, **args).status_code, 403, missing)
        refusals = self.audits('app_credential.rejected', tenant_id=self.tenant)
        self.assertEqual(len(refusals), 4 + 3)
        self.assertTrue(all(event.result == 'failure' and token not in str(event.details) for event in refusals))
        # The other tenant's trail does not learn about the attempt.
        self.assertEqual(self.audits('app_credential.rejected', tenant_id=self.other), [])

    def test_call_without_or_with_unknown_credential(self) -> None:
        app = self.make_app()
        self.assertEqual(self.verify(None, app['id'], self.tenant, CHANNEL).status_code, 401)
        unknown = self.verify('bwa_' + 'x' * 32, app['id'], self.tenant, CHANNEL)
        self.assertEqual((unknown.status_code, unknown.json()['code']), (401, 'app_credential.invalid'))
        self.client.cookies.clear()
        basic = self.client.post('/api/v1/app-calls/verify', headers={'Authorization': 'Basic abc'})
        self.assertEqual(basic.status_code, 401)
        # A tenant API key (bw_live_...) is not an app credential.
        self.assertEqual(self.verify('bw_live_' + 'a' * 24, app['id'], self.tenant, CHANNEL).status_code, 401)

    # -- rotate / revoke --------------------------------------------------------------------

    def test_rotate_without_grace_stops_old_at_once(self) -> None:
        app = self.make_app()
        old = self.issue(app['id']).json()
        rotated = self.call('POST', f'/platform/apps/{app["id"]}/credentials/{old["id"]}/rotate', body={})
        self.assertEqual(rotated.status_code, 200, rotated.text)
        new = rotated.json()
        self.assertNotEqual(new['credential'], old['credential'])
        self.assertEqual((new['rotated_from_id'], new['channel_id'], new['tenant_id']), (old['id'], CHANNEL, str(self.tenant)))
        refused = self.good_call(old['credential'], app['id'])
        self.assertEqual((refused.status_code, refused.json()['code']), (401, 'app_credential.invalid'))
        self.assertEqual(self.good_call(new['credential'], app['id']).status_code, 200)
        statuses = {item['id']: item['status'] for item in self.call('GET', f'/platform/apps/{app["id"]}/credentials').json()['items']}
        self.assertEqual(statuses, {old['id']: 'revoked', new['id']: 'active'})
        events = self.audits('app_credential.rotated', tenant_id=self.tenant)
        self.assertEqual(len(events), 1)
        self.assertNotIn(new['credential'], str(events[0].details))

    def test_rotation_refuses_the_old_credential_at_once_and_has_no_grace_period(self) -> None:
        # PLAN 3.5 / AC-BC02-4 (055 A03): after a rotation the old credential is refused; there is no grace period to ask for.
        app = self.make_app()
        old = self.issue(app['id']).json()
        path = f'/platform/apps/{app["id"]}/credentials/{old["id"]}/rotate'
        asked = self.call('POST', path, body={'grace_minutes': 10})
        self.assertEqual(asked.status_code, 422, asked.text)  # not silently ignored
        self.assertEqual(self.good_call(old['credential'], app['id']).status_code, 200)  # the refused request changed nothing
        new = self.call('POST', path, body={}).json()
        refused = self.good_call(old['credential'], app['id'])
        self.assertEqual((refused.status_code, refused.json()['code']), (401, 'app_credential.invalid'))
        self.assertEqual(self.good_call(new['credential'], app['id']).status_code, 200)
        row = self.credential_row(old['id'])
        self.assertEqual((row.status, row.revoke_reason), ('revoked', 'rotated'))
        self.assertIsNotNone(row.revoked_at)
        self.assertIsNotNone(row.superseded_at)
        again = self.call('POST', path, body={})
        self.assertEqual((again.status_code, again.json()['code']), (409, 'app_credential.revoked'))
        self.assertEqual(self.issue(app['id']).status_code, 409)  # the binding stays single
        self.assertNotIn('grace_minutes', self.audits('app_credential.rotated', tenant_id=self.tenant)[0].details)

    # -- 055 A04: the name rule holds for concurrent writers, not only for the pre-check ----------------

    def racing_check(self):
        """The pre-check of the first request passes because the other writer has not committed yet; any later check is the real one."""
        real, calls = registry_api._ensure_unique, []

        def check(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                return None
            return real(*args, **kwargs)

        return mock.patch.object(registry_api, '_ensure_unique', side_effect=check)

    def test_app_name_is_unique_in_the_database_ignoring_case(self) -> None:
        self.make_app('partner-renewal', 'Partner Renewal')
        with self.assertRaises(IntegrityError):
            with self.session_factory.begin() as db:
                db.add(RegisteredApp(app_key='other-key', name='PARTNER RENEWAL', description='', status='active'))
        self.assertEqual(self.call('GET', '/platform/apps').json()['total'], 1)

    def test_concurrent_create_with_the_same_name_is_409(self) -> None:
        self.make_app('partner-renewal', 'Partner Renewal')
        with self.racing_check():
            raced = self.call('POST', '/platform/apps', body={'app_key': 'other-key', 'name': 'partner renewal', 'description': ''})
        self.assertEqual((raced.status_code, raced.json()['code']), (409, 'app.name_taken'))
        self.assertEqual(self.call('GET', '/platform/apps').json()['total'], 1)
        self.assertEqual(len(self.audits('app.created')), 1)

    def test_concurrent_rename_to_a_taken_name_is_409(self) -> None:
        self.make_app('partner-renewal', 'Partner Renewal')
        second = self.make_app('second-app', 'Second App')
        with self.racing_check():
            raced = self.call('PUT', f'/platform/apps/{second["id"]}', body={
                'name': 'PARTNER RENEWAL', 'description': '', 'row_version': second['row_version'],
            })
        self.assertEqual((raced.status_code, raced.json()['code']), (409, 'app.name_taken'))
        after = self.call('GET', f'/platform/apps/{second["id"]}').json()
        self.assertEqual((after['name'], after['row_version']), ('Second App', second['row_version']))
        self.assertEqual(self.audits('app.updated'), [])

    def test_rotate_errors(self) -> None:
        app = self.make_app()
        other_app = self.make_app('other-app', 'Other App')
        credential = self.issue(app['id']).json()
        path = f'/platform/apps/{app["id"]}/credentials'
        self.assertEqual(self.call('POST', f'{path}/{uuid4()}/rotate', body={}).status_code, 404)
        # Addressed through another app's URL the credential is not revealed.
        self.assertEqual(self.call('POST', f'/platform/apps/{other_app["id"]}/credentials/{credential["id"]}/rotate', body={}).status_code, 404)
        self.assertEqual(self.call('POST', f'{path}/{credential["id"]}/rotate', body={'expires_in_days': 0}).status_code, 422)
        self.assertEqual(self.call('POST', f'{path}/{credential["id"]}/rotate', ADMIN, {}).status_code, 403)
        self.call('POST', f'{path}/{credential["id"]}/revoke', body={})
        revoked = self.call('POST', f'{path}/{credential["id"]}/rotate', body={})
        self.assertEqual((revoked.status_code, revoked.json()['code']), (409, 'app_credential.revoked'))

    def test_revoke_credential(self) -> None:
        app = self.make_app()
        credential = self.issue(app['id']).json()
        path = f'/platform/apps/{app["id"]}/credentials/{credential["id"]}/revoke'
        self.assertEqual(self.call('POST', path, ADMIN, {}).status_code, 403)
        self.assertEqual(self.call('POST', path, body={'reason': 'x' * 201}).status_code, 422)
        self.assertEqual(self.good_call(credential['credential'], app['id']).status_code, 200)
        revoked = self.call('POST', path, body={'reason': 'leaked'})
        self.assertEqual(revoked.status_code, 200, revoked.text)
        self.assertEqual((revoked.json()['status'], revoked.json()['revoke_reason']), ('revoked', 'leaked'))
        refused = self.good_call(credential['credential'], app['id'])
        self.assertEqual((refused.status_code, refused.json()['code']), (401, 'app_credential.invalid'))
        again = self.call('POST', path, body={})
        self.assertEqual((again.status_code, again.json()['code']), (409, 'app_credential.already_revoked'))
        self.assertEqual(self.call('POST', f'/platform/apps/{app["id"]}/credentials/{uuid4()}/revoke', body={}).status_code, 404)
        self.assertEqual(len(self.audits('app_credential.revoked', tenant_id=self.tenant)), 1)
        self.assertEqual(len(self.audits('app_credential.revoked', tenant_id=None)), 1)
        # Revoking frees the binding for a fresh credential.
        self.assertEqual(self.issue(app['id']).status_code, 201)

    # -- offline (AC-BC02-3, credential part) -----------------------------------------------

    def test_offline_revokes_every_credential(self) -> None:
        app = self.make_app()
        mine = self.issue(app['id']).json()
        theirs = self.issue(app['id'], tenant=self.other).json()
        other_app = self.make_app('other-app', 'Other App')
        survivor = self.issue(other_app['id']).json()
        offline = self.call('POST', f'/platform/apps/{app["id"]}/offline', body={'reason': 'retired'})
        self.assertEqual(offline.status_code, 200, offline.text)
        self.assertEqual((offline.json()['status'], offline.json()['row_version']), ('offline', 2))
        for credential in (mine, theirs):
            refused = self.good_call(credential['credential'], app['id'], tenant=UUID(credential['tenant_id']))
            self.assertEqual((refused.status_code, refused.json()['code']), (401, 'app_credential.invalid'))
            self.assertEqual(self.credential_row(credential['id']).revoke_reason, 'app_offline')
        self.assertEqual(self.good_call(survivor['credential'], other_app['id']).status_code, 200)  # untouched
        self.assertEqual(len(self.audits('app.offline')), 1)
        self.assertEqual(self.audits('app.offline')[0].details['revoked_credentials'], '2')
        for tenant in (self.tenant, self.other):
            self.assertEqual(len(self.audits('app_credential.revoked', tenant_id=tenant)), 1)
        again = self.call('POST', f'/platform/apps/{app["id"]}/offline', body={})
        self.assertEqual((again.status_code, again.json()['code']), (409, 'app.already_offline'))
        self.assertEqual(self.call('POST', f'/platform/apps/{uuid4()}/offline', body={}).status_code, 404)
        with self.session_factory() as db:
            self.assertEqual(db.get(RegisteredApp, UUID(app['id'])).status, 'offline')

    def test_offline_app_rejects_a_still_valid_credential_row(self) -> None:
        """Defence in depth: even if a credential row survived, a call for an offline app is refused."""
        app = self.make_app()
        credential = self.issue(app['id']).json()
        with self.session_factory.begin() as db:
            db.get(RegisteredApp, UUID(app['id'])).status = 'offline'
        refused = self.good_call(credential['credential'], app['id'])
        self.assertEqual((refused.status_code, refused.json()['code']), (403, 'app_credential.app_offline'))

    def test_call_refused_when_tenant_unavailable(self) -> None:
        app = self.make_app()
        credential = self.issue(app['id']).json()
        with self.session_factory.begin() as db:
            db.get(Tenant, self.tenant).status = 'suspended'
        refused = self.good_call(credential['credential'], app['id'])
        self.assertEqual((refused.status_code, refused.json()['code']), (403, 'tenant_unavailable'))

    def test_no_sensitive_values_leak_into_audit_or_responses(self) -> None:
        app = self.make_app()
        issued = self.issue(app['id']).json()
        token = issued['credential']
        rotated = self.call('POST', f'/platform/apps/{app["id"]}/credentials/{issued["id"]}/rotate', body={}).json()
        self.good_call(token, app['id'], channel='h5')  # a refused call, too
        with self.session_factory() as db:
            hashes = [row.key_hash for row in db.scalars(select(AppCredential))]
            dump = ' '.join(str(event.details) + event.description for event in db.scalars(select(AuditEvent)))
        for secret in (token, rotated['credential'], *hashes):
            self.assertNotIn(secret, dump)
        listing = self.call('GET', f'/platform/apps/{app["id"]}/credentials').text
        for secret in (token, rotated['credential'], *hashes):
            self.assertNotIn(secret, listing)

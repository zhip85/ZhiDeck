'''T-188/SV-01: cross-device task protocol - submission, target device, delivery, result protocol, expiry, isolation.

Uses the open-API fixture (two tenants; users admin, admin2, viewer, foreign) without re-running that module's tests.
'''

import contextlib
import threading
import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from starlette.websockets import WebSocketDisconnect

import beework.api  # noqa: F401  (load the api package first: avoids the beework.schemas import cycle)
import test_open_api
from beework import device_task_service as service
from beework.api import device_channel
from beework.models import AuditEvent, Membership
from beework.models.device_tasks import DeviceTask, DeviceTaskEvent, WorkbenchDevice
from beework.worker.queue import HANDLERS

BASE = '/api/v1/device-tasks'
DEVICE = '/api/v1/device'
TERMINAL = {'succeeded', 'failed', 'needs_review', 'rejected', 'cancelled', 'expired'}


def bearer(token):
    return {'Authorization': f'Bearer {token}'}


class DeviceTaskTests(unittest.TestCase):
    setUpClass = classmethod(test_open_api.OpenApiTests.setUpClass.__func__)
    tearDownClass = classmethod(test_open_api.OpenApiTests.tearDownClass.__func__)
    login = test_open_api.OpenApiTests.login
    make_assistant = test_open_api.OpenApiTests.make_assistant
    _worker = test_open_api.OpenApiTests._worker

    def setUp(self):
        test_open_api.OpenApiTests.setUp(self)

    # -- helpers ------------------------------------------------------------------------------

    def device(self, user='admin', tenant='tenant', name='D1', online=False):
        with self.session_factory.begin() as db:
            device, token = service.register_device(db, tenant_id=self.ids[tenant], user_id=self.ids[user], name=name)
            if online:
                device.last_seen_at = datetime.now(UTC)
            return device.id, token

    def submit(self, headers, device_id, key=None, kind='file.delete', params=None, level='L2', **extra):
        body = {
            'device_id': str(device_id),
            'action': {'kind': kind, 'params': {'path': 'work/sample.txt'} if params is None else params},
            'confirm_level': level,
            'idempotency_key': key or f'key-{uuid4().hex[:12]}',
            **extra,
        }
        return self.client.post(BASE, json=body, headers=headers)

    def pending(self, token, **params):
        return self.client.get(f'{DEVICE}/tasks/pending', params=params, headers=bearer(token))

    def event(self, token, task_id, attempt=1, seq=1, type='started', **extra):
        body = {'attempt': attempt, 'seq': seq, 'type': type, **extra}
        return self.client.post(f'{DEVICE}/tasks/{task_id}/events', json=body, headers=bearer(token))

    def result(self, token, task_id, seq, outcome='success', payload=None, **extra):
        payload = {'deleted': 'work/sample.txt'} if payload is None else payload
        return self.event(token, task_id, seq=seq, type='result', outcome=outcome, payload=payload, **extra)

    def get_task(self, headers, task_id):
        return self.client.get(f'{BASE}/{task_id}', headers=headers)

    def delivered(self, **kwargs):
        '''An online device with one task already delivered to it: (device_id, token, task_id, portal headers).'''
        device_id, token = self.device(online=True)
        headers = self.login('admin')
        task_id = self.submit(headers, device_id, **kwargs).json()['id']
        self.assertEqual(self.pending(token).status_code, 200)
        return device_id, token, task_id, headers

    def audits(self, *actions, task_id=None):
        with self.session_factory() as db:
            rows = db.scalars(
                select(AuditEvent).where(AuditEvent.action.like('device_task.%')).order_by(AuditEvent.created_at, AuditEvent.id)
            ).all()
        return [
            row for row in rows
            if (not actions or row.action[len('device_task.'):] in actions)
            and (task_id is None or row.details.get('task_id') == str(task_id))
        ]

    def count(self, model, *where):
        with self.session_factory() as db:
            return db.scalar(select(func.count()).select_from(model).where(*where))

    def error(self, response):
        return response.status_code, response.json()['code']

    # -- the state machine ----------------------------------------------------------------------

    def test_the_state_machine_is_versioned_and_covers_the_minimum_set(self):
        headers = self.login('admin')
        body = self.client.get(f'{BASE}/state-machine', headers=headers).json()
        self.assertEqual((body['version'], body['protocol_version']), ('1', '1'))
        self.assertEqual([s['key'] for s in body['states']], list(service.STATES))
        self.assertEqual(
            {s['label'] for s in body['states']},
            {'已提交', '已排队', '已下发', '执行中', '待确认', '成功', '失败', '待核对', '已拒绝', '已取消', '已过期'},
        )
        self.assertEqual({s['key'] for s in body['states'] if s['terminal']}, TERMINAL)
        for key in TERMINAL:
            self.assertEqual(body['transitions'][key], [])
        self.client.cookies.clear()
        self.assertEqual(self.client.get(f'{BASE}/state-machine').status_code, 401)

    # -- submission -----------------------------------------------------------------------------

    def test_a_task_for_an_offline_device_is_queued_and_audited(self):
        device_id, _ = self.device()
        headers = self.login('admin')
        response = self.submit(headers, device_id)
        self.assertEqual(response.status_code, 201, response.text)
        task = response.json()
        self.assertEqual(
            (task['status'], task['status_label'], task['attempt'], task['device_seq'], task['state_machine_version'], task['source']),
            ('queued', '已排队', 1, 1, '1', 'portal'),
        )
        self.assertEqual(len(task['action_digest']), 64)
        self.assertEqual(self.submit(headers, device_id).json()['device_seq'], 2)
        self.assertEqual(
            [a.action for a in self.audits(task_id=task['id'])], ['device_task.submitted', 'device_task.queued']
        )
        self.assertEqual(self.audits('submitted')[0].actor_user_id, self.ids['admin'])

    def test_a_task_for_an_online_device_is_submitted_and_devices_list_only_my_active_ones(self):
        office, _ = self.device(name='Office', online=True)
        self.device(name='Laptop')
        self.device(user='admin2', name='Else', online=True)
        old, _ = self.device(name='Old')
        with self.session_factory.begin() as db:
            service.revoke_device(db, db.get(WorkbenchDevice, old))
        headers = self.login('admin')
        items = self.client.get(f'{BASE}/devices', headers=headers).json()['items']
        self.assertEqual({i['name']: i['online'] for i in items}, {'Office': True, 'Laptop': False})
        self.assertEqual(self.submit(headers, office).json()['status'], 'submitted')
        self.assertEqual(self.audits('queued'), [])

    def test_only_the_selected_device_receives_the_task_and_redelivery_keeps_the_attempt(self):
        d1, t1 = self.device(name='D1', online=True)
        d2, t2 = self.device(name='D2', online=True)
        headers = self.login('admin')
        task = self.submit(headers, d2).json()
        self.assertEqual(self.pending(t1).json()['items'], [])
        items = self.pending(t2).json()['items']
        self.assertEqual(len(items), 1)
        message = items[0]
        self.assertEqual((message['type'], message['protocol_version'], message['task_id'], message['attempt']), ('task.dispatch', '1', task['id'], 1))
        self.assertEqual(message['action'], {'kind': 'file.delete', 'params': {'path': 'work/sample.txt'}})
        self.assertEqual((message['confirm_level'], message['action_digest']), ('L2', task['action_digest']))
        self.assertEqual(self.get_task(headers, task['id']).json()['status'], 'dispatched')
        self.assertEqual(self.pending(t2).json()['items'], [message])  # a reconnect resends the same attempt
        self.assertEqual(self.pending(t2, after_seq=1).json()['items'], [])  # last_ack_seq only filters the downlink
        dispatched = self.audits('dispatched')
        self.assertEqual([a.details['device_id'] for a in dispatched], [str(d2)])
        self.assertEqual(self.get_task(headers, task['id']).json()['attempt'], 1)
        del d1

    def test_the_same_idempotency_key_returns_the_same_task(self):
        device_id, _ = self.device()
        headers = self.login('admin')
        first = self.submit(headers, device_id, key='double-click-1')
        second = self.submit(headers, device_id, key='double-click-1')
        self.assertEqual((first.status_code, second.status_code), (201, 200))
        self.assertEqual(first.json()['id'], second.json()['id'])
        self.assertEqual(self.count(DeviceTask), 1)
        self.assertEqual(len(self.audits('submitted')), 1)
        changed = self.submit(headers, device_id, key='double-click-1', params={'path': 'other.txt'})
        self.assertEqual(self.error(changed), (409, 'device_task.idempotency_conflict'))
        self.assertEqual(self.count(DeviceTask), 1)
        self.assertEqual([a.result for a in self.audits('submit_rejected')], ['failure'])
        mine, _ = self.device(user='admin2', name='Else')
        other = self.login('admin2')
        self.assertEqual(self.submit(other, mine, key='double-click-1').status_code, 201)  # the key is per user
        self.assertEqual(self.count(DeviceTask), 2)

    def test_invalid_submissions_are_refused_and_nothing_is_dispatched(self):
        device_id, _ = self.device(online=True)
        headers = self.login('admin')
        good = {
            'device_id': str(device_id),
            'action': {'kind': 'file.delete', 'params': {'path': 'a'}},
            'confirm_level': 'L2',
            'idempotency_key': 'valid-key-001',
        }
        bad = [
            {k: v for k, v in good.items() if k != 'idempotency_key'},
            {**good, 'idempotency_key': 'short'},
            {**good, 'action': {'kind': 'file.delete'}},
            {**good, 'action': {'kind': 'File Delete', 'params': {}}},
            {**good, 'action': {'kind': 'file.delete', 'params': {'blob': 'x' * 20000}}},
            {**good, 'confirm_level': 'L9'},
            {**good, 'device_id': 'not-a-uuid'},
            {**good, 'unexpected': 1},
        ]
        for body in bad:
            response = self.client.post(BASE, json=body, headers=headers)
            self.assertEqual((response.status_code, response.json()['code']), (422, 'validation.invalid'), list(body))
        self.assertEqual(self.count(DeviceTask), 0)
        l3 = self.client.post(BASE, json={**good, 'confirm_level': 'L3'}, headers=headers)
        self.assertEqual(self.error(l3), (422, 'device_task.confirm_level_denied'))
        self.assertEqual(self.count(DeviceTask), 0)
        self.assertEqual(len(self.audits('submit_rejected')), 1)
        empty = {**good, 'action': {'kind': 'screen.capture', 'params': {}}, 'idempotency_key': 'valid-key-002'}
        self.assertEqual(self.client.post(BASE, json=empty, headers=headers).status_code, 201)  # present but empty is valid
        no_csrf = self.client.post(BASE, json=good, headers={'X-Tenant-ID': str(self.ids['tenant'])})
        self.assertEqual(no_csrf.status_code, 403)

    def test_other_peoples_devices_and_tasks_are_refused(self):
        mine, _ = self.device()
        theirs, _ = self.device(user='admin2', name='Theirs', online=True)
        foreign, _ = self.device(user='foreign', tenant='other', name='Foreign')
        headers = self.login('admin')
        self.assertEqual(self.error(self.submit(headers, theirs)), (403, 'device_task.device_not_owned'))
        for missing in (foreign, uuid4()):
            self.assertEqual(self.error(self.submit(headers, missing)), (404, 'device_task.device_not_found'))
        self.assertEqual(self.count(DeviceTask), 0)
        rejected = self.audits('submit_rejected')
        self.assertEqual(len(rejected), 3)
        self.assertTrue(all(a.result == 'failure' for a in rejected))
        task_id = self.submit(headers, mine).json()['id']
        other = self.login('admin2')
        self.assertEqual(self.get_task(other, task_id).status_code, 404)
        self.assertEqual(self.client.post(f'{BASE}/{task_id}/cancel', headers=other).status_code, 404)
        self.assertEqual(self.client.get(BASE, headers=other).json()['total'], 0)
        foreign_headers = self.login('foreign', self.ids['other'])
        self.assertEqual(self.get_task(foreign_headers, task_id).status_code, 404)
        self.assertEqual(self.client.get(BASE, headers=foreign_headers).json()['total'], 0)
        self.client.cookies.clear()
        self.assertEqual(self.client.get(BASE).status_code, 401)
        with self.session_factory() as db:
            self.assertEqual(db.get(DeviceTask, UUID(task_id)).status, 'queued')

    def test_listing_is_paginated_filtered_and_own(self):
        device_id, _ = self.device()
        mine, _ = self.device(user='admin2', name='Else')
        headers = self.login('admin')
        for _ in range(3):
            self.submit(headers, device_id)
        other = self.login('admin2')
        self.submit(other, mine)
        headers = self.login('admin')
        body = self.client.get(BASE, params={'limit': 2}, headers=headers).json()
        self.assertEqual((len(body['items']), body['total'], body['limit'], body['offset']), (2, 3, 2, 0))
        far = self.client.get(BASE, params={'offset': 10}, headers=headers).json()
        self.assertEqual((far['items'], far['total']), ([], 3))
        self.assertEqual(self.client.get(BASE, params={'limit': 101}, headers=headers).status_code, 422)
        self.assertEqual(self.client.get(BASE, params={'status': 'bogus'}, headers=headers).status_code, 422)
        self.assertEqual(self.client.get(BASE, params={'status': 'queued', 'device_id': str(device_id)}, headers=headers).json()['total'], 3)
        self.assertEqual(self.client.get(BASE, params={'status': 'succeeded'}, headers=headers).json()['total'], 0)

    def test_cancel_only_before_delivery(self):
        device_id, token = self.device(online=True)
        headers = self.login('admin')
        waiting = self.submit(headers, device_id).json()['id']
        cancelled = self.client.post(f'{BASE}/{waiting}/cancel', headers=headers)
        self.assertEqual((cancelled.status_code, cancelled.json()['status']), (200, 'cancelled'))
        self.assertEqual(self.client.post(f'{BASE}/{waiting}/cancel', headers=headers).json()['status'], 'cancelled')
        self.assertEqual(len(self.audits('cancelled')), 1)
        self.assertEqual(self.pending(token).json()['items'], [])  # a cancelled task is never delivered
        sent = self.submit(headers, device_id).json()['id']
        self.pending(token)
        refused = self.client.post(f'{BASE}/{sent}/cancel', headers=headers)
        self.assertEqual(self.error(refused), (409, 'device_task.not_cancellable'))
        self.assertEqual(self.get_task(headers, sent).json()['status'], 'dispatched')

    # -- the device's identity ------------------------------------------------------------------

    def test_the_channel_needs_a_current_device_token(self):
        device_id, token = self.device()
        with self.session_factory.begin() as db:
            rotated = service.rotate_device_token(db, db.get(WorkbenchDevice, device_id))
        for headers in ({}, {'Authorization': 'Bearer nope'}, {'Authorization': f'Basic {rotated}'}, bearer(token)):
            response = self.client.get(f'{DEVICE}/tasks/pending', headers=headers)
            self.assertEqual(self.error(response), (401, 'device.unauthorized'), headers)
        self.assertEqual(self.client.get(f'{DEVICE}/tasks/pending', headers=bearer(rotated)).status_code, 200)
        self.assertEqual(self.client.post(f'{DEVICE}/heartbeat', headers=bearer(rotated)).status_code, 200)
        for path in ('/channel',):
            for headers in ({}, bearer(token), bearer('nope')):
                with self.assertRaises(WebSocketDisconnect):
                    with self.client.websocket_connect(f'{DEVICE}{path}', headers=headers):
                        pass
        with self.session_factory.begin() as db:
            service.revoke_device(db, db.get(WorkbenchDevice, device_id))
        self.assertEqual(self.error(self.client.get(f'{DEVICE}/tasks/pending', headers=bearer(rotated))), (401, 'device.unauthorized'))
        self.assertEqual(self.error(self.event(rotated, uuid4())), (401, 'device.unauthorized'))

    def test_revoking_a_device_closes_its_open_tasks_and_never_reruns_one(self):
        device_id, token = self.device(online=True)
        headers = self.login('admin')
        sent = self.submit(headers, device_id).json()['id']
        running = self.submit(headers, device_id).json()['id']
        self.pending(token)
        self.assertEqual(self.event(token, running, seq=1).status_code, 200)
        waiting = self.submit(headers, device_id).json()['id']
        with self.session_factory.begin() as db:
            self.assertEqual(service.revoke_device(db, db.get(WorkbenchDevice, device_id), self.ids['admin']), 3)
        with self.session_factory.begin() as db:
            self.assertEqual(service.revoke_device(db, db.get(WorkbenchDevice, device_id)), 0)
        statuses = {name: self.get_task(headers, task_id).json()['status'] for name, task_id in (('sent', sent), ('running', running), ('waiting', waiting))}
        self.assertEqual(statuses, {'sent': 'rejected', 'running': 'needs_review', 'waiting': 'cancelled'})
        self.assertEqual(len(self.audits('device_revoked')), 1)
        self.assertEqual(self.client.get(f'{BASE}/devices', headers=headers).json()['items'], [])
        again = self.submit(headers, device_id)
        self.assertEqual(self.error(again), (409, 'device_task.device_revoked'))

    # -- the result protocol ---------------------------------------------------------------------

    def test_a_result_is_deduplicated_by_key_and_accepted_once_per_attempt(self):
        _, token, task_id, headers = self.delivered()
        started = self.event(token, task_id, seq=1)
        self.assertEqual((started.status_code, started.json()['status'], started.json()['terminal']), (200, 'running', False))
        first = self.result(token, task_id, seq=2)
        self.assertEqual((first.status_code, first.json()['status'], first.json()['terminal']), (200, 'succeeded', True))
        ack = first.json()
        # ACK lost: the same event again gets the original acknowledgement and changes nothing
        self.assertEqual(self.result(token, task_id, seq=2).json(), ack)
        self.assertEqual(self.event(token, task_id, seq=1).json(), started.json())
        # the same result under a new seq: still the original acknowledgement, no second terminal
        renumbered = self.result(token, task_id, seq=3)
        self.assertEqual((renumbered.status_code, renumbered.json()), (200, ack))
        self.assertEqual(self.count(DeviceTaskEvent, DeviceTaskEvent.task_id == UUID(task_id)), 2)
        self.assertEqual(self.count(DeviceTaskEvent, DeviceTaskEvent.task_id == UUID(task_id), DeviceTaskEvent.terminal.is_(True)), 1)
        self.assertEqual(len(self.audits('result_recorded', task_id=task_id)), 1)
        self.assertEqual(self.audits('event_rejected'), [])
        # same key, different payload: refused and logged
        changed = self.result(token, task_id, seq=2, payload={'deleted': 'other.txt'})
        self.assertEqual(self.error(changed), (409, 'device_task.event_conflict'))
        # conflicting terminal under a new seq: refused and logged
        conflicting = self.result(token, task_id, seq=4, outcome='failed', payload={})
        self.assertEqual(self.error(conflicting), (409, 'device_task.terminal_conflict'))
        late = self.event(token, task_id, seq=5, type='progress')
        self.assertEqual(self.error(late), (409, 'device_task.already_terminal'))
        self.assertEqual(len(self.audits('event_rejected', task_id=task_id)), 3)
        task = self.get_task(headers, task_id).json()
        self.assertEqual((task['status'], task['outcome'], task['result'], task['attempt']), ('succeeded', 'success', {'deleted': 'work/sample.txt'}, 1))
        self.assertEqual(len(self.audits('result_recorded', task_id=task_id)), 1)
        self.assertEqual([e['seq'] for e in task['events']], [1, 2])

    def test_events_are_checked_against_tenant_device_task_and_attempt(self):
        d1, t1, task_id, headers = self.delivered()
        d2, t2 = self.device(name='D2', online=True)
        foreign_device, foreign_token = self.device(user='foreign', tenant='other', name='Foreign')
        for token in (t2, foreign_token):
            self.assertEqual(self.error(self.event(token, task_id)), (404, 'device_task.not_found'))
        self.assertEqual(self.error(self.event(t2, uuid4())), (404, 'device_task.not_found'))
        self.assertEqual(self.error(self.event(t1, task_id, attempt=2)), (409, 'device_task.attempt_mismatch'))
        self.assertEqual(self.get_task(headers, task_id).json()['status'], 'dispatched')
        self.assertEqual(self.count(DeviceTaskEvent), 0)
        self.assertEqual(len(self.audits('event_rejected')), 4)
        self.assertTrue(all(a.result == 'failure' for a in self.audits('event_rejected')))
        del d1, d2, foreign_device

    def test_malformed_events_are_refused(self):
        _, token, task_id, _ = self.delivered()
        for body in (
            {'attempt': 1, 'seq': 1, 'type': 'result'},
            {'attempt': 1, 'seq': 1, 'type': 'started', 'outcome': 'success'},
            {'attempt': 1, 'seq': 1, 'type': 'bogus'},
            {'attempt': 1, 'seq': 0, 'type': 'started'},
            {'attempt': 0, 'seq': 1, 'type': 'started'},
            {'attempt': 1, 'seq': 1, 'type': 'started', 'extra': 1},
        ):
            response = self.client.post(f'{DEVICE}/tasks/{task_id}/events', json=body, headers=bearer(token))
            self.assertEqual((response.status_code, response.json()['code']), (422, 'validation.invalid'), body)
        self.assertEqual(self.error(self.event(token, task_id, type='progress')), (409, 'device_task.invalid_transition'))
        self.assertEqual(self.count(DeviceTaskEvent), 0)

    def test_a_result_for_a_task_that_was_never_delivered_is_refused(self):
        device_id, token = self.device()
        headers = self.login('admin')
        task_id = self.submit(headers, device_id).json()['id']
        self.assertEqual(self.error(self.result(token, task_id, seq=1)), (409, 'device_task.invalid_transition'))
        self.assertEqual(self.get_task(headers, task_id).json()['status'], 'queued')

    def test_confirmation_running_and_review_paths(self):
        device_id, token = self.device(online=True)
        headers = self.login('admin')
        ids = [self.submit(headers, device_id).json()['id'] for _ in range(3)]
        self.pending(token)
        a, b, c = ids
        self.assertEqual(self.event(token, a, seq=1, type='confirmation_required').json()['status'], 'awaiting_confirmation')
        self.assertEqual(self.event(token, a, seq=2).json()['status'], 'running')
        self.assertEqual(self.event(token, a, seq=3, type='progress', payload={'pct': '50'}).json()['status'], 'running')
        self.assertEqual(self.result(token, a, seq=4).json()['status'], 'succeeded')
        self.event(token, b, seq=1, type='confirmation_required')
        rejected = self.result(token, b, seq=2, outcome='rejected', payload={}, reason='portal rejected')
        self.assertEqual(rejected.json()['status'], 'rejected')
        self.event(token, c, seq=1)
        review = self.result(token, c, seq=2, outcome='needs_review', payload={'why': 'no receipt'}, reason='effect unknown')
        self.assertEqual(review.json()['status'], 'needs_review')
        self.assertEqual(self.error(self.event(token, c, seq=3, type='progress')), (409, 'device_task.already_terminal'))
        detail = self.get_task(headers, c).json()
        self.assertEqual((detail['outcome'], detail['reason']), ('needs_review', 'effect unknown'))
        self.assertEqual(len(self.audits('confirmation_required')), 2)
        self.assertEqual(len(self.audits('rejected', task_id=b)), 1)
        self.assertEqual(len(self.audits('needs_review', task_id=c)), 1)
        self.assertEqual(len(self.audits('started')), 2)

    def test_one_task_audit_trail_in_order(self):
        _, token, task_id, headers = self.delivered()
        self.event(token, task_id, seq=1, type='confirmation_required')
        self.event(token, task_id, seq=2)
        self.result(token, task_id, seq=3)
        self.assertEqual(
            [a.action for a in self.audits(task_id=task_id)],
            [
                'device_task.submitted', 'device_task.dispatched', 'device_task.confirmation_required',
                'device_task.started', 'device_task.result_recorded',
            ],
        )
        self.assertEqual({a.details['correlation_id'] for a in self.audits(task_id=task_id)}, {str(task_id)})
        del headers

    # -- queue expiry ------------------------------------------------------------------------------

    def test_a_queued_task_expires_after_its_validity_and_is_never_delivered(self):
        self.assertIn('device_tasks.expire', HANDLERS)
        device_id, token = self.device()
        headers = self.login('admin')
        first = self.submit(headers, device_id).json()['id']
        second = self.submit(headers, device_id).json()['id']
        now = datetime.now(UTC)
        with self.session_factory() as db:
            self.assertEqual(service.expire_due(db, now + timedelta(hours=71)), 0)
        with self.session_factory() as db:
            device = db.get(WorkbenchDevice, device_id)
            self.assertEqual(service.deliver_pending(db, device, now=now + timedelta(hours=73)), [])  # delivery expires first
        task = self.get_task(headers, first).json()
        self.assertEqual((task['status'], task['reason']), ('expired', '排队超过有效期'))
        self.assertEqual(self.get_task(headers, second).json()['status'], 'expired')
        self.assertEqual(len(self.audits('expired')), 2)
        with self.session_factory() as db:
            service.touch(db, db.get(WorkbenchDevice, device_id), force=True)
        self.assertEqual(self.pending(token).json()['items'], [])
        self.assertEqual(self.error(self.client.post(f'{BASE}/{first}/cancel', headers=headers)), (409, 'device_task.not_cancellable'))
        with self.session_factory() as db:
            self.assertEqual(service.expire_due(db, now + timedelta(hours=74)), 0)

    def test_a_task_delivered_before_expiry_is_not_expired(self):
        _, _, task_id, headers = self.delivered()
        with self.session_factory() as db:
            self.assertEqual(service.expire_due(db, datetime.now(UTC) + timedelta(days=30)), 0)
        self.assertEqual(self.get_task(headers, task_id).json()['status'], 'dispatched')

    # -- the WebSocket channel -------------------------------------------------------------------

    @contextlib.contextmanager
    def settled_channel(self, token):
        """Open the device channel; on leaving, disconnect and wait until the server side has finished its cleanup.

        Starlette's test client cancels the app task right after it sends the disconnect, which a real server (uvicorn)
        does not do. Without the wait that cancel can land inside the channel's own cleanup (the gather in
        device_channel.channel) and surface as CancelledError from the exit of the with-block: a harness race, not a channel bug.
        """
        finished = threading.Event()
        inner = test_open_api.app

        async def watched(scope, receive, send):
            try:
                await inner(scope, receive, send)
            finally:
                if scope['type'] == 'websocket':
                    finished.set()

        with TestClient(watched).websocket_connect(f'{DEVICE}/channel', headers=bearer(token)) as ws:
            yield ws
            ws.close()
            self.assertTrue(finished.wait(10), 'the channel did not finish after the device disconnected')

    def test_the_channel_syncs_acknowledges_and_deduplicates(self):
        device_id, token = self.device(online=True)
        headers = self.login('admin')
        task_id = self.submit(headers, device_id).json()['id']
        with self.settled_channel(token) as ws:
            ws.send_json({'type': 'sync', 'last_ack_seq': 0})
            message = ws.receive_json()
            self.assertEqual((message['type'], message['task_id'], message['attempt'], message['device_seq']), ('task.dispatch', task_id, 1, 1))
            self.assertEqual(ws.receive_json(), {'type': 'sync.complete', 'device_seq': 1})
            ws.send_json({'type': 'event', 'task_id': task_id, 'event': {'attempt': 1, 'seq': 1, 'type': 'started'}})
            started = ws.receive_json()
            self.assertEqual((started['type'], started['status'], started['terminal']), ('event.ack', 'running', False))
            done = {'attempt': 1, 'seq': 2, 'type': 'result', 'outcome': 'success', 'payload': {'deleted': 'work/sample.txt'}}
            ws.send_json({'type': 'event', 'task_id': task_id, 'event': done})
            ack = ws.receive_json()
            self.assertEqual((ack['status'], ack['terminal'], ack['seq']), ('succeeded', True, 2))
            ws.send_json({'type': 'event', 'task_id': task_id, 'event': {**done, 'seq': 3}})
            again = ws.receive_json()
            self.assertEqual(again, ack)  # a new seq does not make a second terminal
            ws.send_json({'type': 'event', 'task_id': task_id, 'event': {**done, 'seq': 4, 'outcome': 'failed'}})
            error = ws.receive_json()
            self.assertEqual((error['type'], error['code'], error['status']), ('error', 'device_task.terminal_conflict', 409))
            ws.send_json({'type': 'event', 'task_id': 'nope', 'event': {}})
            self.assertEqual(ws.receive_json()['code'], 'validation.invalid')
            ws.send_json({'type': 'bogus'})
            self.assertEqual(ws.receive_json()['code'], 'protocol.unknown_frame')
            ws.send_text('not json')
            self.assertEqual(ws.receive_json()['code'], 'protocol.invalid_message')
            ws.send_json({'type': 'sync', 'last_ack_seq': -1})
            self.assertEqual(ws.receive_json()['code'], 'validation.invalid')
            ws.send_json({'type': 'ping'})
            self.assertEqual(ws.receive_json(), {'type': 'pong'})
        self.assertEqual(self.get_task(headers, task_id).json()['status'], 'succeeded')
        self.assertEqual(len(self.audits('result_recorded', task_id=task_id)), 1)

    def test_the_channel_pushes_new_tasks_and_closes_when_the_device_is_revoked(self):
        device_id, token = self.device(online=True)
        headers = self.login('admin')
        with mock.patch.object(device_channel, 'PUSH_POLL_SECONDS', 0.05):
            with self.client.websocket_connect(f'{DEVICE}/channel', headers=bearer(token)) as ws:
                ws.send_json({'type': 'sync', 'last_ack_seq': 0})
                self.assertEqual(ws.receive_json(), {'type': 'sync.complete', 'device_seq': 0})
                task_id = self.submit(headers, device_id).json()['id']
                pushed = ws.receive_json()
                self.assertEqual((pushed['type'], pushed['task_id']), ('task.dispatch', task_id))
                with self.session_factory.begin() as db:
                    service.revoke_device(db, db.get(WorkbenchDevice, device_id))
                with self.assertRaises(WebSocketDisconnect) as closed:
                    ws.receive_json()
                self.assertEqual(closed.exception.code, 4401)
        self.assertEqual(self.get_task(headers, task_id).json()['status'], 'rejected')


    # -- an open channel follows the owner's membership (F01) --------------------------------------

    def suspend_owner(self, user='admin', tenant='tenant'):
        with self.session_factory.begin() as db:
            membership = db.scalar(
                select(Membership).where(Membership.tenant_id == self.ids[tenant], Membership.user_id == self.ids[user])
            )
            membership.status = 'suspended'

    def task_status(self, task_id):
        with self.session_factory() as db:
            return db.scalar(select(DeviceTask.status).where(DeviceTask.id == UUID(task_id)))

    def test_an_open_channel_refuses_results_once_the_owner_is_suspended(self):
        device_id, token = self.device(online=True)
        headers = self.login('admin')
        task_id = self.submit(headers, device_id).json()['id']
        with mock.patch.object(device_channel, 'PUSH_POLL_SECONDS', 3600):  # only the inbound frame can notice
            with self.client.websocket_connect(f'{DEVICE}/channel', headers=bearer(token)) as ws:
                ws.send_json({'type': 'sync', 'last_ack_seq': 0})
                self.assertEqual(ws.receive_json()['type'], 'task.dispatch')
                self.assertEqual(ws.receive_json()['type'], 'sync.complete')
                self.suspend_owner()
                ws.send_json({'type': 'event', 'task_id': task_id, 'event': {'attempt': 1, 'seq': 1, 'type': 'started'}})
                with self.assertRaises(WebSocketDisconnect) as closed:
                    ws.receive_json()
                self.assertEqual(closed.exception.code, 4401)
        self.assertEqual(self.task_status(task_id), 'dispatched')  # the event changed nothing
        self.assertEqual(self.count(DeviceTaskEvent, DeviceTaskEvent.task_id == UUID(task_id)), 0)
        self.assertEqual(self.audits('started', task_id=task_id), [])
        self.assertEqual(self.error(self.event(token, task_id)), (401, 'device.unauthorized'))

    def test_an_open_channel_delivers_nothing_once_the_owner_is_suspended(self):
        device_id, token = self.device()  # offline: the task waits in the queue
        headers = self.login('admin')
        task_id = self.submit(headers, device_id).json()['id']
        self.assertEqual(self.task_status(task_id), 'queued')
        with mock.patch.object(device_channel, 'PUSH_POLL_SECONDS', 3600):
            with self.client.websocket_connect(f'{DEVICE}/channel', headers=bearer(token)) as ws:
                self.suspend_owner()
                ws.send_json({'type': 'sync', 'last_ack_seq': 0})
                with self.assertRaises(WebSocketDisconnect) as closed:
                    ws.receive_json()
                self.assertEqual(closed.exception.code, 4401)
        self.assertEqual(self.task_status(task_id), 'queued')  # never dispatched
        self.assertEqual(self.audits('dispatched', task_id=task_id), [])
        self.assertEqual(self.error(self.pending(token)), (401, 'device.unauthorized'))

    def test_the_service_rechecks_the_owner_when_delivering_and_recording(self):
        device_id, token, task_id, _ = self.delivered()
        with self.session_factory() as db:
            device = db.get(WorkbenchDevice, device_id)  # a device object loaded while the owner was still active
            self.suspend_owner()
            with self.assertRaises(service.ApiError) as delivering:
                service.deliver_pending(db, device)
            self.assertEqual(delivering.exception.status_code, 401)
            body = service.DeviceEventRequest(attempt=1, seq=1, type='started')
            with self.assertRaises(service.ApiError) as recording:
                service.record_event(db, device, UUID(task_id), body)
            self.assertEqual(recording.exception.status_code, 401)
        self.assertEqual(self.task_status(task_id), 'dispatched')

'''T-187/SV-02: cross-end session, confirmation and task-audit correlation (PLAN 3.2, 3.3; AC-WB02-1/2/3).

Reuses the portal-chat fixture (employees emp1, emp2, a foreign tenant employee, one listed portal app) but runs only its own tests.
'''

import threading
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest import mock
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select, update

import beework.api  # noqa: F401  (load the api package first: avoids the beework.schemas import cycle)
import test_portal_chat
from beework import conversations as conversation_service
from beework import cross_end_service as service
from beework import device_task_service
from beework.api import cross_end as cross_end_api
from beework.errors import ApiError
from beework.models import AuditEvent, Membership
from beework.models.conversations import Conversation, Message
from beework.models.cross_end import CrossEndConfirmation, CrossEndMessageKey, TaskAuditLink
from beework.models.device_tasks import DeviceTask, WorkbenchDevice
from beework.schemas.device_tasks import DeviceEventRequest, TaskAction, TaskSubmitRequest

BASE = '/api/v1/cross-end'


class CrossEndTests(test_portal_chat.PortalChatTests):
    def setUp(self) -> None:
        super().setUp()
        self.device = uuid4()
        self.task_devices: dict[str, UUID] = {}

    # -- helpers --------------------------------------------------------------------------------

    def start(self, headers, message='你好', key=None, **extra):
        body = {'message': message, 'client_message_id': key or f'cm-{uuid4().hex[:16]}', 'app_id': self.app_id, **extra}
        return self.client.post(f'{BASE}/sessions', json=body, headers=headers)

    def more(self, headers, session_id, message='继续', key=None, **extra):
        body = {'message': message, 'client_message_id': key or f'cm-{uuid4().hex[:16]}', **extra}
        return self.client.post(f'{BASE}/sessions/{session_id}/messages', json=body, headers=headers)

    def history(self, headers, session_id, **params):
        response = self.client.get(f'{BASE}/sessions/{session_id}/messages', params=params, headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def new_task(self, owner='emp1'):
        # A real SV-01 task of the employee (its device is offline, so it is queued): the only thing a confirmation can be about.
        with self.session_factory.begin() as db:
            device, _ = device_task_service.register_device(
                db, tenant_id=self.ids['tenant'], user_id=self.ids[owner], name=f'dev-{uuid4().hex[:6]}',
            )
            device_id = device.id
        with self.session_factory.begin() as db:
            membership = db.scalar(select(Membership).where(Membership.tenant_id == self.ids['tenant'], Membership.user_id == self.ids[owner]))
            task, _ = device_task_service.submit_task(db, membership, TaskSubmitRequest(
                device_id=device_id, action=TaskAction(kind='file.delete', params={'path': 'work/sample.txt'}), confirm_level='L2',
                idempotency_key=f'task-{uuid4().hex[:16]}',
            ))
            task_id = task.id
        self.task_devices[str(task_id)] = device_id
        return task_id, device_id

    def close_task(self, task_id, owner='emp1'):
        with self.session_factory.begin() as db:
            membership = db.scalar(select(Membership).where(Membership.tenant_id == self.ids['tenant'], Membership.user_id == self.ids[owner]))
            device_task_service.cancel_task(db, membership, UUID(str(task_id)))

    def confirm(self, headers, task_id=None, attempt=1, device_id=None, kind='file.delete', params=None, owner='emp1', **extra):
        if task_id is None:
            task_id, own_device = self.new_task(owner)
            device_id = device_id or own_device
        device_id = device_id or self.task_devices.get(str(task_id), self.device)
        body = {
            'task_id': str(task_id), 'attempt': attempt, 'device_id': str(device_id),
            'action': {'kind': kind, 'params': params or {'path': 'work/sample.txt'}}, **extra,
        }
        return self.client.post(f'{BASE}/confirmations', json=body, headers=headers)

    def decide(self, headers, confirmation_id, decision='approve', source='portal'):
        return self.client.post(
            f'{BASE}/confirmations/{confirmation_id}/decision', json={'decision': decision, 'source': source}, headers=headers,
        )

    def verify(self, headers, confirmation_id, task_id, attempt=1, device_id=None, kind='file.delete', params=None):
        body = {
            'task_id': str(task_id), 'attempt': attempt, 'device_id': str(device_id or self.task_devices.get(str(task_id), self.device)),
            'action': {'kind': kind, 'params': params or {'path': 'work/sample.txt'}},
        }
        return self.client.post(f'{BASE}/confirmations/{confirmation_id}/verify', json=body, headers=headers)

    def approved(self, headers, **kwargs):
        created = self.confirm(headers, **kwargs)
        self.assertEqual(created.status_code, 201, created.text)
        confirmation_id = created.json()['confirmation']['id']
        self.assertEqual(self.decide(headers, confirmation_id).status_code, 200)
        return confirmation_id, created.json()['confirmation']['task_id']

    def audits(self, task_id=None, *stages):
        with self.session_factory() as db:
            rows = db.scalars(select(AuditEvent).where(AuditEvent.action.like('cross_end.%')).order_by(AuditEvent.chain_sequence)).all()
        return [
            r for r in rows
            if (task_id is None or r.details.get('task_id') == str(task_id)) and (not stages or r.action.split('.', 1)[1] in stages)
        ]

    def count(self, model, *where):
        with self.session_factory() as db:
            return db.scalar(select(func.count()).select_from(model).where(*where))

    def status_of(self, confirmation_id):
        with self.session_factory() as db:
            return db.get(CrossEndConfirmation, confirmation_id if not isinstance(confirmation_id, str) else __import__('uuid').UUID(confirmation_id)).status

    # -- AC-WB02-1/2: one session, both ends, server message order --------------------------------

    def test_two_ends_alternate_on_one_session_without_gaps_or_duplicates(self):
        headers = self.emp('emp1')
        first = self.start(headers, '第一轮 来自门户')
        self.assertEqual(first.status_code, 200, first.text)
        session_id = first.json()['session_id']
        for turn in range(3):
            for end in ('workbench', 'portal'):
                reply = self.more(headers, session_id, f'{end} 第{turn + 2}轮')
                self.assertEqual(reply.status_code, 200, reply.text)
                self.assertEqual(reply.json()['session_id'], session_id)
        body = self.history(headers, session_id)
        seqs = [m['seq'] for m in body['messages']]
        self.assertEqual(len(seqs), 14)
        self.assertEqual(seqs, list(range(seqs[0], seqs[0] + 14)))  # no gap, no duplicate
        self.assertEqual([m['role'] for m in body['messages']], ['user', 'assistant'] * 7)
        self.assertEqual(body['last_seq'], seqs[-1])
        # The portal's own read of the same conversation shows the same messages in the same order.
        portal = self.client.get(f'/api/v1/portal/me/conversations/{session_id}/messages', headers=headers).json()
        self.assertEqual([m['id'] for m in portal['messages']], [m['id'] for m in body['messages']])
        listed = self.client.get(f'{BASE}/sessions', headers=headers).json()
        self.assertEqual([s['session_id'] for s in listed['items']], [session_id])
        self.assertEqual(listed['items'][0]['last_seq'], seqs[-1])

    def test_a_session_started_in_the_portal_is_continued_and_read_from_a_cursor(self):
        headers = self.emp('emp1')
        session_id = self.send(headers, '门户发起').json()['conversation_id']  # the ordinary portal chat endpoint
        self.assertEqual(self.more(headers, session_id, 'Workbench 续接').status_code, 200)
        everything = self.history(headers, session_id)
        self.assertEqual(len(everything['messages']), 4)
        page = self.history(headers, session_id, after_seq=everything['messages'][1]['seq'], limit=1)
        self.assertEqual([m['seq'] for m in page['messages']], [everything['messages'][2]['seq']])
        self.assertTrue(page['has_more'])
        tail = self.history(headers, session_id, after_seq=everything['last_seq'])
        self.assertEqual((tail['messages'], tail['has_more'], tail['last_seq']), ([], False, everything['last_seq']))

    # -- idempotent send -------------------------------------------------------------------------

    def test_a_retried_send_with_the_same_key_never_runs_the_agent_twice(self):
        headers = self.emp('emp1')
        first = self.start(headers, '只发一次', key='retry-key-0001')
        self.assertEqual(first.status_code, 200, first.text)
        session_id = first.json()['session_id']
        again = self.start(headers, '只发一次', key='retry-key-0001')
        self.assertEqual(again.status_code, 200, again.text)
        self.assertTrue(again.json()['replayed'])
        self.assertEqual((again.json()['session_id'], again.json()['reply_seq']), (session_id, first.json()['reply_seq']))
        self.assertEqual(again.json()['message']['content'], first.json()['message']['content'])
        self.assertEqual(len(self.history(headers, session_id)['messages']), 2)
        self.assertEqual(self.count(Message, Message.conversation_id == __import__('uuid').UUID(session_id), Message.role == 'user'), 1)
        conflict = self.start(headers, '换了内容', key='retry-key-0001')
        self.assertEqual((conflict.status_code, conflict.json()['code']), (409, 'cross_end.idempotency_conflict'))
        # The key belongs to one employee: another employee may use the same value.
        other = self.start(self.emp('emp2'), '只发一次', key='retry-key-0001')
        self.assertEqual(other.status_code, 200, other.text)
        self.assertNotEqual(other.json()['session_id'], session_id)

    def test_a_send_refused_before_the_runtime_frees_its_key(self):
        headers = self.emp('emp1')
        refused = self.start(headers, '无此应用', key='free-key-00001', app_id=str(uuid4()))
        self.assertEqual(refused.status_code, 404, refused.text)
        self.assertEqual(self.count(CrossEndMessageKey), 0)
        self.assertEqual(self.start(headers, '无此应用', key='free-key-00001').status_code, 200)

    def test_send_validation_and_csrf(self):
        headers = self.emp('emp1')
        self.assertEqual(self.start(headers, '   ').status_code, 422)
        self.assertEqual(self.start(headers, '短键', key='short').status_code, 422)
        self.assertEqual(self.start(headers, '非法键', key='bad key with spaces').status_code, 422)
        no_csrf = {k: v for k, v in headers.items() if k != 'X-CSRF-Token'}
        self.assertEqual(self.start(no_csrf, '无 CSRF').status_code, 403)
        self.assertEqual(self.count(CrossEndMessageKey), 0)

    # -- AC-WB02-3: other employee 403, other tenant 404 ---------------------------------------------

    def test_another_employees_session_is_403_and_audited_and_another_tenants_is_404(self):
        mine = self.emp('emp1')
        session_id = self.start(mine, '我的会话').json()['session_id']
        other = self.emp('emp2')
        for response in (
            self.client.get(f'{BASE}/sessions/{session_id}/messages', headers=other),
            self.more(other, session_id, '想偷看'),
        ):
            self.assertEqual((response.status_code, response.json()['code']), (403, 'cross_end.session_forbidden'))
        self.assertEqual(len(self.audits(None, 'session_denied')), 2)
        mine = self.emp('emp1')  # login() clears the cookies: sign in again as the owner before each owner call
        self.assertEqual(len(self.history(mine, session_id)['messages']), 2)  # nothing was added by the refused send
        foreign = self.login('empforeign', self.ids['other'])
        self.assertEqual(self.client.get(f'{BASE}/sessions/{session_id}/messages', headers=foreign).status_code, 404)
        self.assertEqual(self.more(foreign, session_id, '跨租户').status_code, 404)
        mine = self.emp('emp1')
        self.assertEqual(self.client.get(f'{BASE}/sessions/{uuid4()}/messages', headers=mine).status_code, 404)
        other = self.emp('emp2')
        self.assertEqual(self.client.get(f'{BASE}/sessions', headers=other).json()['total'], 0)
        # A portal conversation the employee deleted is gone for the cross-end API as well.
        mine = self.emp('emp1')
        self.assertEqual(self.client.delete(f'/api/v1/portal/me/conversations/{session_id}', headers=mine).status_code, 204)
        self.assertEqual(self.client.get(f'{BASE}/sessions/{session_id}/messages', headers=mine).status_code, 404)

    def test_unauthenticated_calls_are_401(self):
        self.client.cookies.clear()
        self.assertEqual(self.client.get(f'{BASE}/sessions').status_code, 401)
        self.assertEqual(self.client.get(f'{BASE}/confirmations').status_code, 401)
        self.assertEqual(self.client.get(f'{BASE}/tasks/{uuid4()}/audit').status_code, 401)

    # -- confirmations: one state, one terminal decision ----------------------------------------------

    def test_a_confirmation_is_created_once_per_attempt_and_decided_once(self):
        headers = self.emp('emp1')
        task_id, _ = self.new_task()
        created = self.confirm(headers, task_id=task_id, summary='删除 work/sample.txt')
        self.assertEqual(created.status_code, 201, created.text)
        confirmation = created.json()['confirmation']
        self.assertEqual((confirmation['status'], confirmation['confirm_level'], confirmation['attempt']), ('pending', 'L2', 1))
        replay = self.confirm(headers, task_id=task_id)
        self.assertEqual((replay.status_code, replay.json()['replayed'], replay.json()['confirmation']['id']), (200, True, confirmation['id']))
        self.assertEqual(self.count(CrossEndConfirmation), 1)
        for name, kwargs in {
            'device': dict(device_id=uuid4()), 'action': dict(params={'path': 'work/other.txt'}), 'attempt': dict(attempt=2),
        }.items():
            refused = self.confirm(headers, task_id=task_id, **kwargs)
            self.assertEqual((refused.status_code, refused.json()['code']), (409, 'confirmation.task_mismatch'), name)
        self.assertEqual(self.count(CrossEndConfirmation), 1)
        with self.session_factory.begin() as db:
            db.execute(update(DeviceTask).where(DeviceTask.id == task_id).values(attempt=2))
        self.assertEqual(self.confirm(headers, task_id=task_id, attempt=2).status_code, 201)  # a new attempt of the task is a new confirmation
        first = self.decide(headers, confirmation['id'], 'approve', 'portal')
        self.assertEqual((first.status_code, first.json()['confirmation']['status']), (200, 'approved'))
        late = self.decide(headers, confirmation['id'], 'reject', 'workbench')
        self.assertEqual((late.status_code, late.json()['code']), (409, 'confirmation.already_decided'))
        self.assertEqual(self.status_of(confirmation['id']), 'approved')  # the later decision changed nothing
        stages = [a.action.split('.', 1)[1] for a in self.audits(task_id)]
        self.assertEqual(stages.count('confirmation_requested'), 2)
        self.assertEqual(stages.count('confirmation_approved'), 1)
        self.assertEqual(stages.count('confirmation_decision_rejected'), 1)
        self.assertEqual(stages.count('confirmation_request_rejected'), 3)

    def test_both_ends_see_the_same_confirmation_state(self):
        headers = self.emp('emp1')
        session_id = self.start(headers, '删除样例文件').json()['session_id']
        created = self.confirm(headers, session_id=session_id, source='workbench')
        self.assertEqual(created.status_code, 201, created.text)
        confirmation_id = created.json()['confirmation']['id']
        self.assertEqual(self.client.get(f'{BASE}/sessions', headers=headers).json()['items'][0]['pending_confirmations'], 1)
        self.assertEqual(self.history(headers, session_id)['confirmations'][0]['status'], 'pending')
        self.assertEqual(self.decide(headers, confirmation_id, 'reject', 'portal').status_code, 200)
        self.assertEqual(self.history(headers, session_id)['confirmations'][0]['status'], 'rejected')
        self.assertEqual(self.client.get(f'{BASE}/confirmations/{confirmation_id}', headers=headers).json()['status'], 'rejected')
        listed = self.client.get(f'{BASE}/confirmations', params={'status': 'rejected'}, headers=headers).json()
        self.assertEqual([c['id'] for c in listed], [confirmation_id])
        self.assertEqual(self.client.get(f'{BASE}/sessions', headers=headers).json()['items'][0]['pending_confirmations'], 0)
        self.assertEqual(self.client.get(f'{BASE}/confirmations', params={'status': 'bogus'}, headers=headers).status_code, 422)

    def test_confirmation_validation_and_isolation(self):
        headers = self.emp('emp1')
        self.assertEqual(self.confirm(headers, attempt=0).status_code, 422)
        self.assertEqual(self.confirm(headers, confirm_level='L3').status_code, 422)  # confirm_level L3 is always refused
        self.assertEqual(self.confirm(headers, kind='Bad Kind').status_code, 422)
        self.assertEqual(self.confirm(headers, expires_in_seconds=5).status_code, 422)
        self.assertEqual(self.confirm(headers, params={'blob': 'x' * 9000}).status_code, 422)
        no_csrf = {k: v for k, v in headers.items() if k != 'X-CSRF-Token'}
        self.assertEqual(self.confirm(no_csrf).status_code, 403)
        self.assertEqual(self.count(CrossEndConfirmation), 0)
        created = self.confirm(headers)
        confirmation_id = created.json()['confirmation']['id']
        task_id = created.json()['confirmation']['task_id']
        other = self.emp('emp2')
        self.assertEqual(self.client.get(f'{BASE}/confirmations/{confirmation_id}', headers=other).status_code, 404)
        self.assertEqual(self.decide(other, confirmation_id).status_code, 404)
        self.assertEqual(self.verify(other, confirmation_id, task_id).status_code, 404)
        self.assertEqual(self.confirm(other, task_id=task_id).status_code, 404)  # another employee's task
        self.assertEqual(self.client.get(f'{BASE}/confirmations', headers=other).json(), [])
        foreign = self.login('empforeign', self.ids['other'])
        self.assertEqual(self.confirm(foreign, task_id=task_id).status_code, 404)  # another tenant's task
        self.assertEqual(self.decide(foreign, confirmation_id).status_code, 404)
        self.assertEqual(self.client.get(f'{BASE}/confirmations/{confirmation_id}', headers=foreign).status_code, 404)
        self.assertEqual(self.status_of(confirmation_id), 'pending')
        # Another employee's session cannot be attached to a confirmation either.
        session_id = self.start(self.emp('emp1'), '会话').json()['session_id']
        self.assertEqual(self.confirm(self.emp('emp2'), session_id=session_id, owner='emp2').status_code, 403)

    def test_concurrent_decisions_leave_exactly_one_terminal_state(self):
        headers = self.emp('emp1')
        created = self.confirm(headers).json()['confirmation']
        confirmation_id = __import__('uuid').UUID(created['id'])
        outcomes: list[str] = []
        barrier = threading.Barrier(4)

        def decide(approve: bool) -> None:
            barrier.wait()
            with self.session_factory() as db:
                try:
                    service.decide(db, tenant_id=self.ids['tenant'], user_id=self.ids['emp1'], confirmation_id=confirmation_id, approve=approve, source='portal')
                    outcomes.append('ok')
                except ApiError as error:
                    outcomes.append(error.code)
                except Exception as error:  # noqa: BLE001 - SQLite may refuse a concurrent writer; PostgreSQL does not
                    outcomes.append(type(error).__name__)

        threads = [threading.Thread(target=decide, args=(i % 2 == 0,)) for i in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        self.assertEqual(outcomes.count('ok'), 1, outcomes)
        self.assertIn(self.status_of(created['id']), ('approved', 'rejected'))
        terminal = [a for a in self.audits(created['task_id']) if a.action.endswith(('confirmation_approved', 'confirmation_rejected'))]
        self.assertEqual(len(terminal), 1)

    def test_an_expired_confirmation_cannot_be_decided(self):
        headers = self.emp('emp1')
        created = self.confirm(headers).json()['confirmation']
        with self.session_factory.begin() as db:
            db.execute(update(CrossEndConfirmation).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        self.assertEqual(self.client.get(f'{BASE}/confirmations/{created["id"]}', headers=headers).json()['status'], 'expired')
        late = self.decide(headers, created['id'])
        self.assertEqual((late.status_code, late.json()['code']), (409, 'confirmation.expired'))
        self.assertEqual(self.status_of(created['id']), 'expired')
        self.assertEqual(len(self.audits(created['task_id'], 'confirmation_expired')), 1)

    # -- voucher binding (PLAN 3.3 step 4, case M7) ----------------------------------------------------

    def test_a_voucher_verifies_only_for_the_exact_task_attempt_device_and_action(self):
        headers = self.emp('emp1')
        confirmation_id, task_id = self.approved(headers)
        ok = self.verify(headers, confirmation_id, task_id)
        self.assertEqual((ok.status_code, ok.json()['valid']), (200, True))
        wrong = {
            'task': dict(task_id=uuid4()),
            'attempt': dict(task_id=task_id, attempt=2),
            'device': dict(task_id=task_id, device_id=uuid4()),
            'action': dict(task_id=task_id, params={'path': 'work/other.txt'}),
            'kind': dict(task_id=task_id, kind='file.write'),
        }
        for name, kwargs in wrong.items():
            response = self.verify(headers, confirmation_id, **kwargs)
            self.assertEqual((response.status_code, response.json()['code']), (403, 'confirmation.binding_mismatch'), name)
            self.assertEqual(self.status_of(confirmation_id), 'approved', name)  # a refusal has no side effect
        rejected = [a for a in self.audits(None, 'voucher_rejected') if a.result == 'failure']
        self.assertEqual(len(rejected), len(wrong))
        self.assertTrue(all(a.details['confirmation_id'] == confirmation_id for a in rejected))
        self.assertTrue(any(a.details['task_id'] == task_id and 'action' in a.details['reason'] for a in rejected))

    def test_a_voucher_that_is_pending_rejected_expired_or_revoked_is_refused(self):
        headers = self.emp('emp1')
        created = self.confirm(headers).json()['confirmation']
        pending = self.verify(headers, created['id'], created['task_id'])
        self.assertEqual((pending.status_code, pending.json()['code']), (409, 'confirmation.not_decided'))
        self.assertEqual(self.decide(headers, created['id'], 'reject').status_code, 200)
        rejected = self.verify(headers, created['id'], created['task_id'])
        self.assertEqual((rejected.status_code, rejected.json()['code']), (403, 'confirmation.rejected'))
        confirmation_id, task_id = self.approved(headers)
        with self.session_factory.begin() as db:
            db.execute(update(CrossEndConfirmation).where(CrossEndConfirmation.id == __import__('uuid').UUID(confirmation_id)).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        expired = self.verify(headers, confirmation_id, task_id)
        self.assertEqual((expired.status_code, expired.json()['code']), (403, 'confirmation.expired'))

    # -- revocation ----------------------------------------------------------------------------------

    def test_revoking_authority_refuses_later_approvals_and_vouchers_and_leaves_audit(self):
        headers = self.emp('emp1')
        pending = self.confirm(headers).json()['confirmation']
        confirmation_id, task_id = self.approved(headers)
        with self.session_factory.begin() as db:
            revoked = service.revoke_confirmations(db, tenant_id=self.ids['tenant'], reason='member_suspended', user_id=self.ids['emp1'])
        self.assertEqual(revoked, 2)
        late = self.decide(headers, pending['id'])
        self.assertEqual((late.status_code, late.json()['code']), (409, 'confirmation.revoked'))
        voucher = self.verify(headers, confirmation_id, task_id)
        self.assertEqual((voucher.status_code, voucher.json()['code']), (403, 'confirmation.revoked'))
        self.assertEqual(self.status_of(pending['id']), 'revoked')
        self.assertEqual(len(self.audits(pending['task_id'], 'confirmation_revoked')), 1)
        self.assertEqual(self.client.get(f'{BASE}/confirmations/{pending["id"]}', headers=headers).json()['revoked_reason'], 'member_suspended')

    def test_suspending_or_removing_a_member_revokes_their_confirmations_in_the_same_transaction(self):
        mine = self.emp('emp1')
        suspended = self.confirm(mine).json()['confirmation']
        removed_one = self.confirm(mine).json()['confirmation']
        untouched = self.confirm(self.emp('emp2'), owner='emp2').json()['confirmation']
        admin = self.login('admin')
        response = self.client.patch(f'/api/v1/members/{self.ids["emp1"]}/status', json={'status': 'suspended'}, headers=admin)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual((self.status_of(suspended['id']), self.status_of(removed_one['id'])), ('revoked', 'revoked'))
        self.assertEqual(self.status_of(untouched['id']), 'pending')
        self.assertEqual(self.client.delete(f'/api/v1/members/{self.ids["emp2"]}', headers=admin).status_code, 204)
        self.assertEqual(self.status_of(untouched['id']), 'revoked')
        self.assertTrue(self.audits(untouched['task_id'], 'confirmation_revoked'))

    def test_one_task_id_gathers_portal_device_and_server_events_in_order(self):
        headers = self.emp('emp1')
        task_id, device_id = self.new_task()
        other_task, _ = self.new_task()

        def report(stage, source, key, task=task_id, **extra):
            return self.client.post(f'{BASE}/tasks/{task}/audit', json={'stage': stage, 'source': source, 'event_key': key, **extra}, headers=headers)

        # The state events come from the real SV-01 task protocol, not from what a client reports (052 F03).
        with self.session_factory() as db:
            device = db.get(WorkbenchDevice, device_id)
            self.assertEqual(len(device_task_service.deliver_pending(db, device)), 1)
        created = self.confirm(headers, task_id=task_id, source='workbench').json()['confirmation']
        self.assertEqual(self.decide(headers, created['id'], 'approve', 'portal').status_code, 200)
        with self.session_factory() as db:
            device = db.get(WorkbenchDevice, device_id)
            device_task_service.record_event(db, device, task_id, DeviceEventRequest(attempt=1, seq=1, type='started'))
        self.assertEqual(report('task_executed', 'workbench', 'executed-001', attempt=1, confirmation_id=created['id']).status_code, 200)
        with self.session_factory() as db:
            device = db.get(WorkbenchDevice, device_id)
            device_task_service.record_event(db, device, task_id, DeviceEventRequest(attempt=1, seq=2, type='result', outcome='success'))
        body = self.client.get(f'{BASE}/tasks/{task_id}/audit', headers=headers).json()
        self.assertEqual(
            [(e['stage'], e['source']) for e in body['items']],
            [('device_task.submitted', 'server'), ('device_task.queued', 'server'), ('device_task.dispatched', 'server'),
             ('confirmation_requested', 'workbench'), ('confirmation_approved', 'portal'), ('device_task.started', 'server'),
             ('task_executed', 'workbench'), ('device_task.result_recorded', 'server')],
        )
        self.assertEqual([e['seq'] for e in body['items']], list(range(1, 9)))
        self.assertEqual((body['task_id'], body['correlation_id'], body['total']), (str(task_id), str(task_id), 8))
        self.assertTrue(all(e['details']['task_id'] == str(task_id) for e in body['items']))
        self.assertEqual(self.client.get(f'{BASE}/tasks/{other_task}/audit', headers=headers).json()['total'], 2)  # another task is not mixed in

    def test_client_audit_reports_are_idempotent_and_validated(self):
        headers = self.emp('emp1')
        task_id, _ = self.new_task()
        url = f'{BASE}/tasks/{task_id}/audit'
        base = self.count(TaskAuditLink, TaskAuditLink.task_id == task_id)  # the server's own events of the task
        body = {'stage': 'task_executed', 'source': 'workbench', 'event_key': 'executed-key-1', 'attempt': 1, 'details': {'a': 'b'}}
        first = self.client.post(url, json=body, headers=headers)
        again = self.client.post(url, json=body, headers=headers)
        self.assertEqual((first.status_code, first.json()['replayed'], again.status_code, again.json()['replayed']), (200, False, 200, True))
        self.assertEqual(self.count(TaskAuditLink, TaskAuditLink.task_id == task_id), base + 1)
        self.assertEqual(len(self.audits(task_id)), 1)
        changed = self.client.post(url, json={**body, 'details': {'a': 'different'}}, headers=headers)
        self.assertEqual((changed.status_code, changed.json()['code']), (409, 'audit.event_conflict'))
        self.assertEqual(self.count(TaskAuditLink, TaskAuditLink.task_id == task_id), base + 1)
        self.assertEqual(len(self.audits(task_id, 'event_rejected')), 1)
        # Confirmation, voucher and task-state events are written by the server only; a client cannot forge them.
        for stage in ('confirmation_approved', 'voucher_rejected', 'task_started', 'task_result', 'task_submitted', 'nonsense'):
            self.assertEqual(self.client.post(url, json={**body, 'stage': stage, 'event_key': 'forge-key-001'}, headers=headers).status_code, 422, stage)
        self.assertEqual(self.client.post(url, json={**body, 'event_key': 'x'}, headers=headers).status_code, 422)
        self.assertEqual(self.client.post(url, json={**body, 'event_key': 'big-details-1', 'details': {'k': 'v' * 600}}, headers=headers).status_code, 422)
        other_confirmation = self.confirm(headers).json()['confirmation']['id']
        mismatch = self.client.post(url, json={**body, 'event_key': 'mismatch-001', 'confirmation_id': other_confirmation}, headers=headers)
        self.assertEqual((mismatch.status_code, mismatch.json()['code']), (422, 'audit.confirmation_mismatch'))
        no_csrf = {k: v for k, v in headers.items() if k != 'X-CSRF-Token'}
        self.assertEqual(self.client.post(url, json={**body, 'event_key': 'no-csrf-0001'}, headers=no_csrf).status_code, 403)

    def test_task_audit_is_private_to_the_task_owner(self):
        headers = self.emp('emp1')
        task_id, _ = self.new_task()
        url = f'{BASE}/tasks/{task_id}/audit'
        body = {'stage': 'task_executed', 'source': 'workbench', 'event_key': 'executed-own1', 'attempt': 1}
        self.assertEqual(self.client.post(url, json=body, headers=headers).status_code, 200)
        other = self.emp('emp2')
        self.assertEqual(self.client.get(url, headers=other).status_code, 404)
        self.assertEqual(self.client.post(url, json={**body, 'event_key': 'executed-oth1'}, headers=other).status_code, 404)
        foreign = self.login('empforeign', self.ids['other'])
        self.assertEqual(self.client.get(url, headers=foreign).status_code, 404)  # the task is not visible across tenants
        self.assertEqual(self.client.post(url, json=body, headers=foreign).status_code, 404)  # nor can another tenant write into it
        self.assertEqual(self.count(TaskAuditLink, TaskAuditLink.task_id == task_id, TaskAuditLink.tenant_id == self.ids['other']), 0)
        headers = self.emp('emp1')
        self.assertEqual(self.client.get(url, headers=headers).json()['total'], 3)  # submitted, queued and the one client report
        self.assertEqual(self.client.get(f'{BASE}/tasks/{uuid4()}/audit', headers=headers).status_code, 404)

    # -- 052 F02: the task record is the only authority -------------------------------------------------

    def test_an_unknown_task_gets_no_confirmation_and_no_audit_trail(self):
        headers = self.emp('emp1')
        unknown = uuid4()
        self.assertEqual(self.confirm(headers, task_id=unknown).status_code, 404)
        url = f'{BASE}/tasks/{unknown}/audit'
        body = {'stage': 'task_executed', 'source': 'workbench', 'event_key': 'unknown-0001', 'attempt': 1}
        self.assertEqual(self.client.post(url, json=body, headers=headers).status_code, 404)
        self.assertEqual(self.client.get(url, headers=headers).status_code, 404)
        self.assertEqual(self.count(CrossEndConfirmation), 0)
        self.assertEqual(self.count(TaskAuditLink, TaskAuditLink.task_id == unknown), 0)
        task_id, _ = self.new_task()
        foreign = self.login('empforeign', self.ids['other'])
        self.assertEqual(self.client.post(f'{BASE}/tasks/{task_id}/audit', json=body, headers=foreign).status_code, 404)
        self.assertEqual(self.count(TaskAuditLink, TaskAuditLink.task_id == task_id, TaskAuditLink.tenant_id == self.ids['other']), 0)
        self.assertEqual(self.count(AuditEvent, AuditEvent.tenant_id == self.ids['other'], AuditEvent.action.like('cross_end.%')), 0)

    def test_a_confirmation_request_must_match_the_real_task(self):
        headers = self.emp('emp1')
        task_id, _ = self.new_task()
        wrong = {
            'device': dict(device_id=uuid4()), 'attempt': dict(attempt=2), 'kind': dict(kind='file.write'),
            'params': dict(params={'path': 'work/other.txt'}),
        }
        for name, kwargs in wrong.items():
            refused = self.confirm(headers, task_id=task_id, **kwargs)
            self.assertEqual((refused.status_code, refused.json()['code']), (409, 'confirmation.task_mismatch'), name)
        self.assertEqual(self.count(CrossEndConfirmation), 0)
        rejected = self.audits(task_id, 'confirmation_request_rejected')
        self.assertEqual(len(rejected), len(wrong))
        self.assertTrue(all(a.details['reason'].startswith('task_mismatch:') for a in rejected))
        self.assertEqual(self.confirm(headers, task_id=task_id).status_code, 201)  # the task's own binding is accepted

    def test_a_closed_task_takes_no_new_confirmation_and_its_voucher_is_void(self):
        headers = self.emp('emp1')
        closed_id, _ = self.new_task()
        confirmation_id, task_id = self.approved(headers)
        self.close_task(closed_id)
        self.close_task(task_id)
        refused = self.confirm(headers, task_id=closed_id)
        self.assertEqual((refused.status_code, refused.json()['code']), (409, 'confirmation.task_closed'))
        voucher = self.verify(headers, confirmation_id, task_id)
        self.assertEqual((voucher.status_code, voucher.json()['code']), (409, 'confirmation.task_closed'))
        self.assertEqual(len(self.audits(closed_id, 'confirmation_request_rejected')), 1)

    def test_a_voucher_is_checked_against_the_real_task_record(self):
        headers = self.emp('emp1')
        confirmation_id, task_id = self.approved(headers)
        other_device = uuid4()
        with self.session_factory.begin() as db:  # a confirmation row bound to a device the task does not run on
            db.execute(update(CrossEndConfirmation).where(CrossEndConfirmation.id == UUID(confirmation_id)).values(device_id=other_device))
        refused = self.verify(headers, confirmation_id, task_id, device_id=other_device)
        self.assertEqual((refused.status_code, refused.json()['code']), (403, 'confirmation.binding_mismatch'))
        self.assertTrue(any('device' in a.details['reason'] for a in self.audits(task_id, 'voucher_rejected')))
        unknown = uuid4()  # an approved confirmation for a task that does not exist is no voucher
        forged = CrossEndConfirmation(
            id=uuid4(), tenant_id=self.ids['tenant'], user_id=self.ids['emp1'], device_id=self.device, task_id=unknown, attempt=1,
            action_kind='file.delete', action_digest=service.action_digest('file.delete', {'path': 'work/sample.txt'}, None),
            summary='forged', confirm_level='L2', status='approved', expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        with self.session_factory.begin() as db:
            db.add(forged)
        response = self.verify(headers, forged.id, unknown, device_id=self.device)
        self.assertEqual((response.status_code, response.json()['code']), (403, 'confirmation.binding_mismatch'))
        self.assertEqual(self.count(TaskAuditLink, TaskAuditLink.task_id == unknown), 0)

    # -- 052 F04: a send interrupted after the runtime took it ------------------------------------------

    def test_a_send_interrupted_after_the_runtime_took_it_is_recovered_and_never_run_twice(self):
        headers = self.emp('emp1')
        key = 'crash-key-00001'
        with mock.patch('beework.api.portal_chat.wait_for_reply', side_effect=RuntimeError('process died')):
            try:
                self.start(headers, '会中断', key=key)
            except RuntimeError:
                pass
        with self.session_factory() as db:
            held = db.scalar(select(CrossEndMessageKey).where(CrossEndMessageKey.client_message_id == key))
            self.assertEqual(held.status, 'accepted')  # set in the very commit that stored the message
            session_id, run_id, user_seq = held.session_id, held.run_id, held.user_seq
        self.assertTrue(session_id and run_id and user_seq)
        with self.session_factory.begin() as db:  # long past the old ten-minute window that used to free the key
            db.execute(update(CrossEndMessageKey).values(updated_at=datetime.now(UTC) - timedelta(hours=1)))
        waiting = self.start(headers, '会中断', key=key)
        self.assertEqual((waiting.status_code, waiting.json()['code']), (409, 'cross_end.send_accepted'))
        with self.session_factory.begin() as db:
            conversation_service.append_message(db, db.get(Conversation, session_id), 'assistant', '补发的回答', run_id=run_id)
        done = self.start(headers, '会中断', key=key)
        self.assertEqual(done.status_code, 200, done.text)
        self.assertTrue(done.json()['replayed'])
        self.assertEqual((done.json()['message']['content'], done.json()['user_seq'], done.json()['session_id']), ('补发的回答', user_seq, str(session_id)))
        self.assertEqual(self.start(headers, '会中断', key=key).json()['replayed'], True)
        self.assertEqual(self.count(Message, Message.conversation_id == session_id, Message.role == 'user'), 1)  # never run again

    # -- 055 F04: freeing a stale key must be exclusive with the key being accepted --------------------

    def left_pending(self, headers, message, key):
        with mock.patch('beework.api.portal_chat.run_chat', side_effect=RuntimeError('process died')):
            try:
                self.start(headers, message, key=key)
            except RuntimeError:
                pass
        with self.session_factory.begin() as db:  # the key stays pending, long past the stale window
            db.execute(update(CrossEndMessageKey).where(CrossEndMessageKey.client_message_id == key).values(
                updated_at=datetime.now(UTC) - timedelta(hours=1)))

    def test_reclaiming_a_stale_key_never_deletes_one_the_original_send_accepted_meanwhile(self):
        headers = self.emp('emp1')
        key = 'race-key-00001'
        self.left_pending(headers, '会竞争', key)
        state = {'done': False}
        real_aware = cross_end_api._aware

        def aware_after_original_accepts(value):
            if not state['done']:  # the original request commits its acceptance after the retry read the stale key, before it frees it
                state['done'] = True
                with self.session_factory.begin() as db:
                    db.execute(update(CrossEndMessageKey).where(CrossEndMessageKey.client_message_id == key).values(
                        status='accepted', run_id=uuid4(), user_seq=1))
            return real_aware(value)

        with mock.patch.object(cross_end_api, '_aware', aware_after_original_accepts), mock.patch('beework.api.portal_chat.run_chat') as runtime:
            response = self.start(headers, '会竞争', key=key)
        self.assertEqual((response.status_code, response.json()['code']), (409, 'cross_end.send_accepted'))
        runtime.assert_not_called()  # the runtime is never started a second time
        with self.session_factory() as db:
            held = db.scalars(select(CrossEndMessageKey).where(CrossEndMessageKey.client_message_id == key)).all()
        self.assertEqual([h.status for h in held], ['accepted'])

    def test_a_send_whose_key_was_reclaimed_is_not_accepted_by_the_runtime(self):
        headers = self.emp('emp1')
        key = 'race-key-00002'

        def runtime(payload, membership, db, *, on_user_message=None):
            with self.session_factory.begin() as other:  # a retry freed the key while this send was starting
                other.execute(delete(CrossEndMessageKey).where(CrossEndMessageKey.client_message_id == key))
            on_user_message(SimpleNamespace(conversation_id=uuid4(), run_id=uuid4(), seq=1))
            raise AssertionError('the runtime must not go on once its key was freed')

        with mock.patch('beework.api.portal_chat.run_chat', side_effect=runtime):
            response = self.start(headers, '被回收', key=key)
        self.assertEqual((response.status_code, response.json()['code']), (409, 'cross_end.send_in_progress'))
        self.assertEqual(self.count(CrossEndMessageKey, CrossEndMessageKey.client_message_id == key), 0)


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    for name in loader.getTestCaseNames(CrossEndTests):
        if name in CrossEndTests.__dict__:  # only this module's tests, not the inherited portal-chat ones
            suite.addTest(CrossEndTests(name))
    return suite


if __name__ == '__main__':
    unittest.main()

"""R25 immutable committed actions, actor identities and transaction rollback."""
import json

from test_r04 import PIN, register
from test_r11 import trip
from test_r13 import offered, respond
from test_r14 import transition
from test_r17 import capture
from test_r19 import refund
from test_r20 import paid
from test_r22 import start


def history(service, owner, kind, identifier):
    return service.request(f'/{kind}/{identifier}/audit',
                           headers=service.owner_headers('rider', owner['id'], PIN))


def check(items, identifier):
    assert items and len({item['id'] for item in items}) == len(items)
    assert len({item['sequence'] for item in items}) == len(items)
    for item in items:
        assert set(item) == {'id', 'sequence', 'actor_id', 'entity_id', 'action', 'occurred_at', 'operation_key'}
        assert item['entity_id'] == identifier and item['actor_id'] and item['action']
        assert type(item['sequence']) is int and item['sequence'] > 0
        assert item['occurred_at'] == '2026-11-19T08:00:00Z'
    assert items == sorted(items, key=lambda item: (item['occurred_at'], item['sequence']))


def test_audit_history(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, charged, near = paid(service)
    assert refund(service, owner, charged['id'], 100, 'audit-refund')[0] == 201
    status, _, trips = history(service, owner, 'trips', requested['id'])
    assert status == 200
    check(trips['items'], requested['id'])
    assert trips['items'][0]['actor_id'] == owner['id']
    assert sum(item['actor_id'] == near['id'] for item in trips['items']) >= 3, 'Assigned/start/complete actions identify the acting driver'
    assert len({item['action'] for item in trips['items']}) >= 4
    status, _, payments = history(service, owner, 'payments', charged['id'])
    assert status == 200
    check(payments['items'], charged['id'])
    assert {item['operation_key'] for item in payments['items']} == {'authorization-key', 'capture-key', 'audit-refund'}
    assert len(payments['items']) == 3 and all(item['actor_id'] == owner['id'] for item in payments['items'])


def test_audit_access(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, charged, _ = paid(service)
    status, _, original = history(service, owner, 'trips', requested['id'])
    assert status == 200
    status, _, other = register(service, 'unrelated@example.test')
    assert status == 201
    for kind, identifier in (('trips', requested['id']), ('payments', charged['id'])):
        status, _, error = history(service, other, kind, identifier)
        assert status == 403 and set(error) == {'error'}
        assert service.request(f'/{kind}/{identifier}/audit')[0] == 401
        before = history(service, owner, kind, identifier)[2]
        for method in ('POST', 'PATCH', 'DELETE'):
            assert service.request(f'/{kind}/{identifier}/audit', method, {'action': 'forged'},
                                   headers=service.owner_headers('rider', owner['id'], PIN))[0] in (404, 405)
        assert history(service, owner, kind, identifier)[2] == before
    assert history(service, owner, 'trips', requested['id'])[2] == original


def test_same_time_actions(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, charged, near = paid(service)
    assert refund(service, owner, charged['id'], 10, 'stable-refund')[0] == 201
    status, _, before_trip = history(service, owner, 'trips', requested['id'])
    assert status == 200
    before_payment = history(service, owner, 'payments', charged['id'])[2]
    assert transition(service, near, requested['id'], 'complete')[0] == 200
    assert capture(service, owner, charged['id'])[0] == 200
    assert refund(service, owner, charged['id'], 10, 'stable-refund')[0] == 201
    assert history(service, owner, 'trips', requested['id'])[2] == before_trip
    assert history(service, owner, 'payments', charged['id'])[2] == before_payment
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    recovered = start(services, tmp_path)
    assert history(recovered, owner, 'trips', requested['id'])[2] == before_trip
    assert history(recovered, owner, 'payments', charged['id'])[2] == before_payment
    check(before_trip['items'], requested['id'])
    check(before_payment['items'], charged['id'])


def test_audit_transaction(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, near, _, offer = offered(service)
    status, _, before = history(service, owner, 'trips', requested['id'])
    assert status == 200
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    fault = {'MOBILITY_FAULTS': json.dumps({'point': 'assignment.before_commit', 'occurrence': 1, 'action': 'raise_io_error'}),
             'MOBILITY_FAULT_STATE': str(tmp_path / 'fault.json')}
    faulty = start(services, tmp_path, extra=fault)
    assert respond(faulty, near, offer['id'], 'accept')[0] == 503
    assert history(faulty, owner, 'trips', requested['id'])[2] == before
    assert trip(faulty, owner['id'], requested['id'])[2]['status'] == 'requested'
    assert faulty.request(f"/trips/{requested['id']}/complete", 'POST', {},
                          headers=faulty.owner_headers('rider', owner['id'], PIN))[0] == 403
    assert history(faulty, owner, 'trips', requested['id'])[2] == before, 'Authorization denial is not a successful business action'
    assert respond(faulty, near, offer['id'], 'accept')[0] == 200
    after = history(faulty, owner, 'trips', requested['id'])[2]
    assert len(after['items']) == len(before['items']) + 1
    assert after['items'][:-1] == before['items']
    assert after['items'][-1]['actor_id'] == near['id']

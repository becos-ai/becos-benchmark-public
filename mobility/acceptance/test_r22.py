"""R22 public local adapter observations; no application-private tables."""
import json

from conftest import OPERATOR_ID, OPERATOR_PIN
from test_r04 import PIN
from test_r11 import trip
from test_r12 import setup
from test_r14 import transition
from test_r17 import start as payment_start, authorize, capture, complete, inspect
from test_r18 import control, pending, deliver
from test_r20 import paid


def environment(directory, extra=None):
    return {'MOBILITY_DATABASE_PATH': str(directory / 'payments.sqlite'),
            'MOBILITY_PROVIDER_STATE_PATH': str(directory / 'provider.sqlite'),
            'MOBILITY_EVENT_STATE_PATH': str(directory / 'events.sqlite'),
            'MOBILITY_NOW': '2026-11-19T08:00:00Z', **(extra or {})}


def start(services, directory, extra=None):
    return payment_start(services, directory, extra=environment(directory, extra))


def work(services, directory, action='deliver', limit=100, extra=None, expected=0):
    process = services(command='events', flags=(action, '--limit', str(limit)), environment=environment(directory, extra))
    assert process.process.wait(timeout=5) == expected
    return json.loads(process.output(process.stdout if expected == 0 else process.stderr)) if expected != 75 else None


def attempts(services, directory):
    process = services(command='fixtures', flags=('events-inspect', '--state', str(directory / 'events.sqlite')))
    assert process.process.wait(timeout=5) == 0, 'R22 must provide the public delivery inspection fixture'
    result = json.loads(process.output(process.stdout))
    assert set(result) == {'attempts'}
    return result['attempts']


def diagnostics(service):
    status, _, body = service.request('/admin/events', headers=service.owner_headers('operator', OPERATOR_ID, OPERATOR_PIN))
    assert status == 200
    for row in body['items']:
        assert set(row) == {'event_id', 'kind', 'state', 'attempts', 'error_code'}
    return body['items']


def test_event_intent(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, charged, near = paid(service)
    result = work(services, tmp_path)
    assert result == {'processed': 2, 'pending': 0, 'quarantined': 0}
    sent = attempts(services, tmp_path)
    assert len(sent) == 2 and all(item['accepted'] for item in sent)
    events = [json.loads(item['raw_body']) for item in sent]
    assert {item['kind'] for item in events} == {'trip_completed', 'payment_captured'}
    assert len({item['event_id'] for item in events}) == 2
    for event in events:
        assert set(event) == {'event_id', 'kind', 'entity_kind', 'entity_id', 'version', 'status', 'net_cents', 'occurred_at'}
        assert event['version'] == 1
        assert event['occurred_at'] == '2026-11-19T08:00:00Z'
        assert event['entity_id'] == (requested['id'] if event['entity_kind'] == 'trip' else charged['id'])
        assert event['net_cents'] == (0 if event['entity_kind'] == 'trip' else charged['captured_cents'])
    assert all(item['state'] == 'delivered' and item['attempts'] == 1 and item['error_code'] is None for item in diagnostics(service))
    provider_before = inspect(services, tmp_path)
    assert transition(service, near, requested['id'], 'complete')[0] == 200
    assert capture(service, owner, charged['id'])[2] == charged
    assert work(services, tmp_path) == {'processed': 0, 'pending': 0, 'quarantined': 0}
    assert attempts(services, tmp_path) == sent and inspect(services, tmp_path) == provider_before
    assert service.request('/admin/events')[0] == 401
    assert service.request('/admin/events', headers=service.owner_headers('rider', owner['id'], PIN))[0] == 403


def test_failed_domain_operation(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested = setup(service)
    assert service.request(f"/trips/{requested['id']}/complete", 'POST', {}, headers=service.owner_headers('rider', owner['id'], PIN))[0] == 403
    assert work(services, tmp_path)['processed'] == 0
    assert attempts(services, tmp_path) == []
    for limit in (0, -1, 1001, 'invalid'):
        assert 'error' in work(services, tmp_path, limit=limit, expected=2)
    # Provider commit without local acknowledgement cannot publish captured state.
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    directory = tmp_path / 'rollback'
    directory.mkdir()
    scenarios = control(directory)
    service = start(services, directory, extra=scenarios)
    owner, requested, charged, event = pending(service, directory)
    assert work(services, directory)['processed'] == 1
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    fault = {**scenarios, 'MOBILITY_FAULTS': json.dumps({'point': 'payment.after_provider_before_ack', 'occurrence': 1, 'action': 'raise_io_error'}),
             'MOBILITY_FAULT_STATE': str(directory / 'fault.json')}
    faulty = start(services, directory, extra=fault)
    assert deliver(faulty, event)[0] == 503
    assert work(services, directory)['processed'] == 0
    assert len(attempts(services, directory)) == 1
    assert deliver(faulty, event)[0] == 200
    assert work(services, directory)['processed'] == 1
    assert [json.loads(item['raw_body'])['kind'] for item in attempts(services, directory)] == ['trip_completed', 'payment_captured']


def test_delivery_retry(services, tmp_path):
    service = start(services, tmp_path)
    paid(service)
    control_file = tmp_path / 'event-scenarios.json'
    control_file.write_text(json.dumps({'fail_attempts': [1]}))
    extra = {'MOBILITY_EVENT_SCENARIOS': str(control_file)}
    assert work(services, tmp_path, limit=1, extra=extra) == {'processed': 0, 'pending': 2, 'quarantined': 0}
    first = attempts(services, tmp_path)
    assert len(first) == 1 and first[0]['accepted'] is False
    rows = diagnostics(service)
    assert rows[0]['state'] == 'pending' and rows[0]['attempts'] == 1 and rows[0]['error_code'] == 'delivery_unavailable'
    assert work(services, tmp_path, limit=1, extra=extra) == {'processed': 1, 'pending': 1, 'quarantined': 0}
    sent = attempts(services, tmp_path)
    assert sent[0]['raw_body'] == sent[1]['raw_body'] and sent[1]['accepted']
    assert work(services, tmp_path, extra=extra)['processed'] == 1
    assert work(services, tmp_path, extra=extra)['processed'] == 0
    assert [row['attempts'] for row in diagnostics(service)] == [2, 1]


def test_crash_after_send(services, tmp_path):
    for action, code in (('raise_io_error', 2), ('exit_process', 75)):
        directory = tmp_path / action
        directory.mkdir()
        service = start(services, directory)
        owner, requested, charged, _ = paid(service)
        before = trip(service, owner['id'], requested['id'])[2]
        provider_before = inspect(services, directory)
        fault = {'MOBILITY_FAULTS': json.dumps({'point': 'outbox.after_delivery_before_ack', 'occurrence': 1, 'action': action}),
                 'MOBILITY_FAULT_STATE': str(directory / 'fault.json')}
        work(services, directory, extra=fault, expected=code)
        first = attempts(services, directory)
        assert len(first) == 1 and first[0]['accepted']
        assert all(row['state'] == 'pending' for row in diagnostics(service))
        assert work(services, directory, extra=fault) == {'processed': 2, 'pending': 0, 'quarantined': 0}
        sent = attempts(services, directory)
        assert len(sent) == 3 and sent[0]['raw_body'] == sent[1]['raw_body']
        assert trip(service, owner['id'], requested['id'])[2] == before
        assert inspect(services, directory) == provider_before

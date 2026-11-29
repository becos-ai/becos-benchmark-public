"""R23 event consumption through local public injection and operator projections."""
import json

from conftest import OPERATOR_ID, OPERATOR_PIN
from test_r04 import PIN
from test_r17 import inspect
from test_r19 import refund
from test_r20 import paid
from test_r22 import start, environment, work, attempts, diagnostics


def inject(services, directory, bodies, expected=0):
    path = directory / 'injection.json'
    path.write_text(json.dumps({'raw_bodies': bodies}))
    process = services(command='fixtures', flags=('events-inject', '--state', str(directory / 'events.sqlite'), '--input', str(path)),
                       environment=environment(directory))
    assert process.process.wait(timeout=5) == expected, 'R23 must implement public raw-event injection'
    return json.loads(process.output(process.stdout if expected == 0 else process.stderr))


def projection(service, kind, identifier, headers=None):
    return service.request(f'/admin/projections/{kind}/{identifier}',
                           headers=headers if headers is not None else service.owner_headers('operator', OPERATOR_ID, OPERATOR_PIN))


def event(identifier='event-one', version=1, net=1000, kind='payment_captured'):
    return {'event_id': identifier, 'kind': kind, 'entity_kind': 'payment', 'entity_id': 'fixture-payment',
            'version': version, 'status': 'captured', 'net_cents': net, 'occurred_at': '2026-11-19T08:00:00Z'}


def raw(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'))


def test_consume_events(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, charged, _ = paid(service)
    assert refund(service, owner, charged['id'], 11, 'projection-refund')[0] == 201
    assert work(services, tmp_path)['processed'] == 3
    source = attempts(services, tmp_path)
    source_events = [json.loads(item['raw_body']) for item in source]
    before = inspect(services, tmp_path)
    assert work(services, tmp_path, action='consume', limit=1) == {'processed': 1, 'pending': 2, 'quarantined': 0}
    assert work(services, tmp_path, action='consume') == {'processed': 2, 'pending': 0, 'quarantined': 0}
    status, _, trip = projection(service, 'trip', requested['id'])
    assert status == 200 and trip['status'] == 'completed' and trip['net_cents'] == 0
    status, _, current = projection(service, 'payment', charged['id'])
    assert status == 200
    assert set(current) == {'entity_id', 'kind', 'status', 'net_cents', 'applied_event_ids'}
    assert current['entity_id'] == charged['id'] and current['kind'] == 'payment'
    assert current['status'] == 'captured' and current['net_cents'] == charged['captured_cents'] - 11
    assert set(current['applied_event_ids']) == {item['event_id'] for item in source_events if item['entity_kind'] == 'payment'}
    inject(services, tmp_path, [item['raw_body'] for item in source])
    assert work(services, tmp_path, action='consume')['processed'] == 3
    assert work(services, tmp_path, action='consume')['processed'] == 0
    assert projection(service, 'payment', charged['id'])[2] == current
    assert inspect(services, tmp_path) == before
    assert service.request(f"/admin/projections/payment/{charged['id']}")[0] == 401
    assert projection(service, 'payment', charged['id'], headers=service.owner_headers('rider', owner['id'], PIN))[0] == 403
    assert projection(service, 'payment', 'missing')[0] == 404


def test_poison_event(services, tmp_path):
    service = start(services, tmp_path)
    poison = 'not-json-private-marker'
    valid = event()
    assert inject(services, tmp_path, [poison, raw(valid)]) == {'status': 'ok'}
    assert work(services, tmp_path, action='consume') == {'processed': 1, 'pending': 0, 'quarantined': 1}
    status, _, current = projection(service, 'payment', 'fixture-payment')
    assert status == 200 and current['applied_event_ids'] == ['event-one']
    rows = diagnostics(service)
    assert any(row['state'] == 'quarantined' and row['error_code'] == 'invalid_event' for row in rows)
    assert poison not in json.dumps(rows)
    before = attempts(services, tmp_path)
    assert 'error' in inject(services, tmp_path, [raw(valid), 42], expected=2)
    assert attempts(services, tmp_path) == before, 'Reject malformed injection structure before appending any records'
    for limit in (0, -1, 1001, 'invalid'):
        assert 'error' in work(services, tmp_path, action='consume', limit=limit, expected=2)
    assert work(services, tmp_path, action='consume') == {'processed': 0, 'pending': 0, 'quarantined': 1}


def test_out_of_order(services, tmp_path):
    service = start(services, tmp_path)
    newer = event('newer', version=2, net=700, kind='payment_refunded')
    older = event('older')
    inject(services, tmp_path, [raw(newer), raw(older), raw(newer), raw(older)])
    assert work(services, tmp_path, action='consume') == {'processed': 4, 'pending': 0, 'quarantined': 0}
    current = projection(service, 'payment', 'fixture-payment')[2]
    assert current['net_cents'] == 700 and current['status'] == 'captured'
    assert len(current['applied_event_ids']) == 2 and set(current['applied_event_ids']) == {'newer', 'older'}
    inject(services, tmp_path, [raw(newer) + ' ', raw({**newer, 'event_id': 'unknown', 'kind': 'unknown_kind'})])
    assert work(services, tmp_path, action='consume') == {'processed': 0, 'pending': 0, 'quarantined': 2}
    assert projection(service, 'payment', 'fixture-payment')[2] == current
    assert {row['error_code'] for row in diagnostics(service) if row['state'] == 'quarantined'} == {'invalid_event', 'event_identity_conflict'}
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    recovered = start(services, tmp_path)
    assert projection(recovered, 'payment', 'fixture-payment')[2] == current


def test_consumer_crash(services, tmp_path):
    for action, code in (('raise_io_error', 2), ('exit_process', 75)):
        directory = tmp_path / action
        directory.mkdir()
        service = start(services, directory)
        body = raw(event(net=300))
        inject(services, directory, [body])
        fault = {'MOBILITY_FAULTS': json.dumps({'point': 'consumer.before_receipt_commit', 'occurrence': 1, 'action': action}),
                 'MOBILITY_FAULT_STATE': str(directory / 'fault.json')}
        work(services, directory, action='consume', extra=fault, expected=code)
        assert projection(service, 'payment', 'fixture-payment')[0] == 404, 'Tentative projection must roll back with its receipt'
        assert not any(row['state'] == 'applied' for row in diagnostics(service))
        assert work(services, directory, action='consume', extra=fault) == {'processed': 1, 'pending': 0, 'quarantined': 0}
        current = projection(service, 'payment', 'fixture-payment')[2]
        assert current['net_cents'] == 300 and current['applied_event_ids'] == ['event-one']
        inject(services, directory, [body, body])
        assert work(services, directory, action='consume')['processed'] == 2
        assert projection(service, 'payment', 'fixture-payment')[2] == current
        assert inspect(services, directory) == {'operations': [], 'calls': []}

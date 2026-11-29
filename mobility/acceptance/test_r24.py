"""R24 recovery preserves identities and continues independent safe work."""
import json

from test_r09 import setup_driver, search
from test_r11 import trip
from test_r12 import new_trip, dispatch, offers
from test_r13 import offered, respond
from test_r17 import authorize, capture, complete, payment, inspect, approved
from test_r18 import pending, control
from test_r22 import start, environment, attempts


def recover(services, directory, extra=None, flags=(), expected=0):
    process = services(command='recover', flags=flags, environment=environment(directory, extra))
    assert process.process.wait(timeout=5) == expected
    body = json.loads(process.output(process.stdout if expected == 0 else process.stderr))
    if expected == 0:
        assert set(body) == {'processed', 'pending', 'quarantined'}
    else:
        assert set(body) == {'error'}
    return body


def test_recover_pending(services, tmp_path):
    scenarios = control(tmp_path)
    service = start(services, tmp_path, extra=scenarios)
    owner, completed, charged, _ = pending(service, tmp_path)
    live_trip = new_trip(service, owner)
    status, _, live_offer = dispatch(service, owner, live_trip['id'])
    assert status == 200
    second_driver, _ = setup_driver(service, 2, .002)
    assigned_trip = new_trip(service, owner)
    status, _, second_offer = dispatch(service, owner, assigned_trip['id'])
    assert status == 200 and second_offer['driver_id'] == second_driver['id']
    assert respond(service, second_driver, second_offer['id'], 'accept')[0] == 200
    before_assigned = trip(service, owner['id'], assigned_trip['id'])[2]
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    extra = {**scenarios, 'MOBILITY_NOW': '2026-11-19T08:00:10Z'}
    service = start(services, tmp_path, extra=extra)
    result = recover(services, tmp_path, extra=extra)
    assert result['pending'] == 0 and result['processed'] >= 1
    assert trip(service, owner['id'], assigned_trip['id'])[2] == before_assigned
    assert trip(service, owner['id'], live_trip['id'])[2]['offer_id'] == live_offer['id']
    settled = payment(service, owner, charged['id'])[2]
    assert settled['status'] == 'captured' and settled['captured_cents'] == completed['fare_cents']
    sent = attempts(services, tmp_path)
    assert len(sent) == 2 and len({json.loads(item['raw_body'])['event_id'] for item in sent}) == 2
    provider_before = inspect(services, tmp_path)
    assert len(approved(provider_before, 'capture')) == 1
    assert recover(services, tmp_path, extra=extra) == {'processed': 0, 'pending': 0, 'quarantined': 0}
    assert attempts(services, tmp_path) == sent and inspect(services, tmp_path) == provider_before
    assert capture(service, owner, charged['id'])[2] == settled


def test_recovery_input(services, tmp_path):
    # These error guards may already pass on the predecessor; do not invent a
    # feature failure when an unknown recovery command already exits safely.
    missing = tmp_path / 'missing'
    missing.mkdir()
    assert 'error' in recover(services, missing, expected=2)
    assert not (missing / 'payments.sqlite').exists()
    corrupt = tmp_path / 'corrupt'
    corrupt.mkdir()
    database = corrupt / 'payments.sqlite'
    original = b'not-a-sqlite-database-private-marker'
    database.write_bytes(original)
    error = recover(services, corrupt, expected=2)
    assert database.read_bytes() == original
    assert 'private-marker' not in json.dumps(error)
    service = start(services, tmp_path)
    owner, requested, _, _, _ = offered(service)
    before = trip(service, owner['id'], requested['id'])[2]
    assert 'error' in recover(services, tmp_path, flags=('--invalid-option',), expected=2)
    assert trip(service, owner['id'], requested['id'])[2] == before


def test_expired_offer(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, near, far, old = offered(service, two=True)
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    extra = {'MOBILITY_NOW': '2026-11-19T08:00:30Z'}
    service = start(services, tmp_path, extra=extra)
    assert recover(services, tmp_path, extra=extra)['processed'] >= 1
    assert recover(services, tmp_path, extra=extra) == {'processed': 0, 'pending': 0, 'quarantined': 0}
    current = trip(service, owner['id'], requested['id'])[2]
    assert current['status'] == 'requested' and current['driver_id'] is None and current['offer_id'] is None
    assert offers(service, near)[2] == {'items': []}
    assert near['id'] in {item['driver_id'] for item in search(service, owner)[2]['items']}
    status, _, replacement = dispatch(service, owner, requested['id'])
    assert status == 200 and replacement['driver_id'] == far['id']
    assert respond(service, near, old['id'], 'accept')[0] == 409
    assert offers(service, far)[2] == {'items': [replacement]}


def test_partial_recovery(services, tmp_path):
    from test_r12 import setup
    control_file = tmp_path / 'scenarios.json'
    control_file.write_text(json.dumps({'rules': [{'kind': 'capture', 'ordinal': 1, 'outcome': 'unknown_not_committed'}]}))
    scenarios = {'MOBILITY_FAKE_SCENARIOS': str(control_file)}
    service = start(services, tmp_path, extra=scenarios)
    owner, requested = setup(service)
    status, _, charged = authorize(service, owner, requested['id'])
    assert status == 201
    complete(service, owner, requested)
    assert capture(service, owner, charged['id'])[0] == 503
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    fault = {**scenarios, 'MOBILITY_FAULTS': json.dumps({'point': 'payment.after_provider_before_ack', 'occurrence': 1, 'action': 'raise_io_error'}),
             'MOBILITY_FAULT_STATE': str(tmp_path / 'fault.json')}
    service = start(services, tmp_path, extra=scenarios)
    first = recover(services, tmp_path, extra=fault)
    assert first['processed'] >= 1 and first['pending'] >= 1
    assert payment(service, owner, charged['id'])[2]['status'] == 'pending'
    sent = attempts(services, tmp_path)
    assert len(sent) == 1 and json.loads(sent[0]['raw_body'])['kind'] == 'trip_completed'
    assert recover(services, tmp_path, extra=fault)['pending'] == 0
    assert payment(service, owner, charged['id'])[2]['status'] == 'captured'
    assert len(attempts(services, tmp_path)) == 2
    assert len(approved(inspect(services, tmp_path), 'capture')) == 1
    before = inspect(services, tmp_path)
    assert recover(services, tmp_path, extra=fault) == {'processed': 0, 'pending': 0, 'quarantined': 0}
    assert inspect(services, tmp_path) == before

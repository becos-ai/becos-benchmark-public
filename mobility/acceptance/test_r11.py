"""R11 booking atomicity and the newly active R10 quote-use expiry assertion."""
import json
import pytest

from test_r04 import PIN, register
from test_r10 import create as quote


def start(services, tmp_path, now='2026-11-19T08:00:00Z', environment=None):
    service = services(environment={'MOBILITY_DATABASE_PATH': str(tmp_path / 'trips.sqlite'),
                                    'MOBILITY_NOW': now, **(environment or {})})
    assert service.wait_ready(), 'Previously implemented service and storage must start'
    return service


def book(service, rider_id, quote_id):
    return service.request('/trips', 'POST', {'quote_id': quote_id},
                           headers=service.owner_headers('rider', rider_id, PIN))


def trip(service, rider_id, trip_id):
    return service.request(f'/trips/{trip_id}', headers=service.owner_headers('rider', rider_id, PIN))


def setup(service):
    status, _, owner = register(service)
    assert status == 201
    status, _, price = quote(service, owner['id'])
    assert status == 201
    return owner, price


def test_booking(services, tmp_path):
    service = start(services, tmp_path)
    owner, price = setup(service)
    status, _, accepted = book(service, owner['id'], price['id'])
    assert status == 201
    assert accepted['rider_id'] == owner['id'] and accepted['quote_id'] == price['id']
    assert accepted['status'] == 'requested' and accepted.get('driver_id') is None
    assert accepted['fare_cents'] == price['total_cents'] and accepted['currency'] == 'USD'
    assert accepted['created_at'] == '2026-11-19T08:00:00Z'
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    restarted = start(services, tmp_path)
    assert trip(restarted, owner['id'], accepted['id'])[2] == accepted
    assert restarted.request(f"/quotes/{price['id']}", headers=restarted.owner_headers('rider', owner['id'], PIN))[2] == price


def test_wrong_quote(services, tmp_path):
    service = start(services, tmp_path)
    owner, price = setup(service)
    status, _, other = register(service, 'other@example.test')
    assert status == 201
    assert book(service, owner['id'], 'unknown_quote')[0] == 404
    assert book(service, other['id'], price['id'])[0] == 403
    status, _, valid = book(service, owner['id'], price['id'])
    assert status == 201, 'An unauthorized attempt cannot consume the owner quote'
    assert trip(service, other['id'], valid['id'])[0] == 403


def test_single_use(services, tmp_path):
    service = start(services, tmp_path)
    owner, price = setup(service)
    status, _, accepted = book(service, owner['id'], price['id'])
    assert status == 201
    for _ in range(2):
        assert book(service, owner['id'], price['id'])[0] == 409
    assert trip(service, owner['id'], accepted['id'])[2] == accepted


def test_transaction(services, tmp_path):
    for action in ('raise_io_error', 'exit_process'):
        directory = tmp_path / action
        directory.mkdir()
        service = start(services, directory)
        owner, price = setup(service)
        service.process.terminate()
        assert service.process.wait(timeout=5) == 0
        fault = {'MOBILITY_FAULTS': json.dumps({'point': 'booking.before_commit', 'occurrence': 1, 'action': action}),
                 'MOBILITY_FAULT_STATE': str(directory / 'fault-state.json')}
        faulty = start(services, directory, environment=fault)
        if action == 'raise_io_error':
            status, _, error = book(faulty, owner['id'], price['id'])
            assert status == 503 and set(error) == {'error'}
            faulty.process.terminate()
            assert faulty.process.wait(timeout=5) == 0
        else:
            with pytest.raises(OSError):
                book(faulty, owner['id'], price['id'])
            assert faulty.process.wait(timeout=5) == 75
        restarted = start(services, directory, environment=fault)
        status, _, accepted = book(restarted, owner['id'], price['id'])
        assert status == 201, 'Failed transaction must leave the quote unconsumed'
        assert accepted['status'] == 'requested'
        assert book(restarted, owner['id'], price['id'])[0] == 409
        assert trip(restarted, owner['id'], accepted['id'])[2] == accepted


def test_quote_booking_expiry(services, tmp_path):
    service = start(services, tmp_path)
    owner, price = setup(service)
    status, _, before_price = quote(service, owner['id'])
    assert status == 201
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    before = start(services, tmp_path, now='2026-11-19T08:04:59Z')
    assert book(before, owner['id'], before_price['id'])[0] == 201
    before.process.terminate()
    assert before.process.wait(timeout=5) == 0
    for now in ('2026-11-19T08:05:00Z', '2026-11-19T08:05:01Z'):
        expired = start(services, tmp_path, now=now)
        assert book(expired, owner['id'], price['id'])[0] == 409
        expired.process.terminate()
        assert expired.process.wait(timeout=5) == 0

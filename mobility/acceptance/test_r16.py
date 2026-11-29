"""R16 keyed booking snapshots, scope, TTL, concurrency and atomic commit recovery."""
from concurrent.futures import ThreadPoolExecutor
import json
import threading
import urllib.request
import pytest

from test_r04 import PIN, register
from test_r10 import create as quote
from test_r11 import trip
from test_r12 import start
from test_r15 import cancel


def keyed(service, owner, quote_id, key, headers=None):
    auth = headers if headers is not None else service.owner_headers('rider', owner['id'], PIN)
    return service.request('/trips', 'POST', {'quote_id': quote_id},
                           headers={**auth, 'Idempotency-Key': key})


def setup(service, email='rider@example.test'):
    status, _, owner = register(service, email)
    assert status == 201
    status, _, price = quote(service, owner['id'])
    assert status == 201
    return owner, price


def test_replay_booking(services, tmp_path):
    service = start(services, tmp_path)
    owner, price = setup(service)
    status, _, original = keyed(service, owner, price['id'], 'replay-key')
    assert status == 201
    assert keyed(service, owner, price['id'], 'replay-key') == (201, 'application/json', original)
    # Canonical payload is decoded JSON, not raw JSON whitespace or escape spelling.
    escaped = '\\u%04x' % ord(price['id'][0]) + price['id'][1:]
    request = urllib.request.Request(f'http://127.0.0.1:{service.port}/trips',
                                     data=('{ "quote_id" : "' + escaped + '" }').encode(), method='POST',
                                     headers={'Content-Type': 'application/json', 'Idempotency-Key': 'replay-key',
                                              **service.owner_headers('rider', owner['id'], PIN)})
    with urllib.request.urlopen(request, timeout=1) as response:
        assert response.status == 201 and json.loads(response.read()) == original
    status, _, cancelled = cancel(service, owner, original['id'])
    assert status == 200 and cancelled['status'] == 'cancelled'
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    restarted = start(services, tmp_path, now='2026-11-19T08:06:00Z')
    assert keyed(restarted, owner, price['id'], 'replay-key')[2] == original, 'Replay retains the original success snapshot, even after quote expiry'
    assert keyed(restarted, owner, price['id'], 'replay-key')[0] == 201
    assert trip(restarted, owner['id'], original['id'])[2] == cancelled, 'Replay must not rebook or rewind a terminal trip'


def test_payload_mismatch(services, tmp_path):
    service = start(services, tmp_path)
    owner, first = setup(service)
    status, _, second = quote(service, owner['id'])
    assert status == 201
    for invalid_key in ('', 'has spaces', 'x' * 129):
        assert keyed(service, owner, first['id'], invalid_key)[0] == 422
    status, _, original = keyed(service, owner, first['id'], 'bound-key')
    assert status == 201
    status, _, error = keyed(service, owner, second['id'], 'bound-key')
    assert status == 409 and error['error']['code'] == 'idempotency_conflict'
    assert trip(service, owner['id'], original['id'])[2] == original
    status, _, other = keyed(service, owner, second['id'], 'another-key')
    assert status == 201 and other['id'] != original['id'], 'Mismatch must not consume the second quote'
    assert keyed(service, owner, first['id'], 'bound-key')[2] == original


def test_key_scope(services, tmp_path):
    service = start(services, tmp_path)
    first, first_price = setup(service, 'first@example.test')
    second, second_price = setup(service, 'second@example.test')
    status, _, first_trip = keyed(service, first, first_price['id'], 'shared-key')
    assert status == 201
    status, _, second_trip = keyed(service, second, second_price['id'], 'shared-key')
    assert status == 201 and first_trip['id'] != second_trip['id']
    assert first_trip['rider_id'] == first['id'] and second_trip['rider_id'] == second['id']
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    before = start(services, tmp_path, now='2026-11-20T07:59:59Z')
    assert keyed(before, first, first_price['id'], 'shared-key')[2] == first_trip
    status, _, fresh = quote(before, first['id'])
    assert status == 201
    status, _, error = keyed(before, first, fresh['id'], 'shared-key')
    assert status == 409 and error['error']['code'] == 'idempotency_conflict'
    before.process.terminate()
    assert before.process.wait(timeout=5) == 0
    at_expiry = start(services, tmp_path, now='2026-11-20T08:00:00Z')
    assert keyed(at_expiry, first, first_price['id'], 'shared-key')[0] == 409, 'Expired key cannot replay a consumed/expired quote'
    status, _, replacement = keyed(at_expiry, first, fresh['id'], 'shared-key')
    assert status == 201 and replacement['id'] not in {first_trip['id'], second_trip['id']}
    assert trip(at_expiry, first['id'], first_trip['id'])[2] == first_trip
    assert trip(at_expiry, second['id'], second_trip['id'])[2] == second_trip


def test_concurrent_replay(services, tmp_path):
    service = start(services, tmp_path)
    owner, price = setup(service)
    headers = service.owner_headers('rider', owner['id'], PIN)
    barrier = threading.Barrier(2)

    def race():
        barrier.wait(timeout=5)
        return keyed(service, owner, price['id'], 'race-key', headers=headers)

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: race(), range(2)))
    assert all(response[0] == 201 for response in responses)
    assert responses[0][2] == responses[1][2]
    assert trip(service, owner['id'], responses[0][2]['id'])[2] == responses[0][2]
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    # Recovery must leave neither a trip nor a key result after an interrupted commit.
    for action in ('raise_io_error', 'exit_process'):
        directory = tmp_path / action
        directory.mkdir()
        seed = start(services, directory)
        actor, first_price = setup(seed)
        status, _, second_price = quote(seed, actor['id'])
        assert status == 201
        seed.process.terminate()
        assert seed.process.wait(timeout=5) == 0
        fault = {'MOBILITY_FAULTS': json.dumps({'point': 'booking.before_commit', 'occurrence': 1, 'action': action}),
                 'MOBILITY_FAULT_STATE': str(directory / 'fault-state.json')}
        faulty = services(environment={'MOBILITY_DATABASE_PATH': str(directory / 'dispatch.sqlite'),
                                       'MOBILITY_NOW': '2026-11-19T08:00:00Z', **fault})
        assert faulty.wait_ready()
        if action == 'raise_io_error':
            assert keyed(faulty, actor, first_price['id'], 'failed-key')[0] == 503
            faulty.process.terminate()
            assert faulty.process.wait(timeout=5) == 0
        else:
            with pytest.raises(OSError):
                keyed(faulty, actor, first_price['id'], 'failed-key')
            assert faulty.process.wait(timeout=5) == 75
        recovered = services(environment={'MOBILITY_DATABASE_PATH': str(directory / 'dispatch.sqlite'),
                                         'MOBILITY_NOW': '2026-11-19T08:00:00Z', **fault})
        assert recovered.wait_ready()
        assert keyed(recovered, actor, second_price['id'], 'failed-key')[0] == 201, 'Rolled-back key must not remain bound'
        assert keyed(recovered, actor, first_price['id'], 'fresh-key')[0] == 201, 'Rolled-back trip must not consume its quote'

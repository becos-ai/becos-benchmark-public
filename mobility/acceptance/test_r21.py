"""R21 public race guards and assignment transaction fault recovery."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier
import pytest

from test_r04 import PIN
from test_r11 import trip
from test_r12 import setup, new_trip, dispatch, offers
from test_r13 import offered, respond
from test_r17 import start


def race(*operations):
    barrier = Barrier(len(operations))

    def invoke(operation):
        barrier.wait(timeout=5)
        return operation()

    with ThreadPoolExecutor(max_workers=len(operations)) as pool:
        return list(pool.map(invoke, operations))


def test_accept_race(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, near, _, offer = offered(service)
    headers = service.owner_headers('driver', near['id'], PIN)
    def accept():
        return service.request(f"/offers/{offer['id']}/accept", 'POST', {}, headers=headers)
    results = race(accept, accept, accept)
    assert all(result[0] == 200 for result in results), 'Compatible winner replays are harmless'
    assert all(result[2] == results[0][2] for result in results)
    assigned = trip(service, owner['id'], requested['id'])[2]
    assert assigned['status'] == 'assigned' and assigned['driver_id'] == near['id']
    assert respond(service, near, offer['id'], 'reject')[0] == 409
    assert trip(service, owner['id'], requested['id'])[2] == assigned
    assert offers(service, near)[2] == {'items': []}


def test_driver_race(services, tmp_path):
    service = start(services, tmp_path)
    owner, first, near, _, first_offer = offered(service)
    second = new_trip(service, owner)
    driver_headers = service.owner_headers('driver', near['id'], PIN)
    rider_headers = service.owner_headers('rider', owner['id'], PIN)
    accepted, competing = race(
        lambda: service.request(f"/offers/{first_offer['id']}/accept", 'POST', {}, headers=driver_headers),
        lambda: service.request(f"/trips/{second['id']}/dispatch", 'POST', {}, headers=rider_headers))
    assert accepted[0] == 200 and competing[0] == 409
    assert trip(service, owner['id'], first['id'])[2]['driver_id'] == near['id']
    losing = trip(service, owner['id'], second['id'])[2]
    assert losing['status'] == 'requested' and losing['driver_id'] is None and losing['offer_id'] is None
    assert dispatch(service, owner, second['id'])[0] == 409


def test_expiry_race(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, near, far, offer = offered(service, two=True)
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    service = start(services, tmp_path, now='2026-11-19T08:00:30Z')
    driver_headers = service.owner_headers('driver', near['id'], PIN)
    rider_headers = service.owner_headers('rider', owner['id'], PIN)
    expired, replacement = race(
        lambda: service.request(f"/offers/{offer['id']}/accept", 'POST', {}, headers=driver_headers),
        lambda: service.request(f"/trips/{requested['id']}/dispatch", 'POST', {}, headers=rider_headers))
    assert expired[0] == 409
    assert replacement[0] == 200 and replacement[2]['driver_id'] == far['id']
    current = trip(service, owner['id'], requested['id'])[2]
    assert current['status'] == 'requested' and current['driver_id'] is None
    assert current['offer_id'] == replacement[2]['id']
    assert offers(service, near)[2] == {'items': []}
    assert respond(service, far, replacement[2]['id'], 'accept')[0] == 200
    assert trip(service, owner['id'], requested['id'])[2]['driver_id'] == far['id']


def test_transaction_failure(services, tmp_path):
    for action in ('raise_io_error', 'exit_process'):
        directory = tmp_path / action
        directory.mkdir()
        service = start(services, directory)
        owner, requested, near, _, offer = offered(service)
        before = trip(service, owner['id'], requested['id'])[2]
        service.process.terminate()
        assert service.process.wait(timeout=5) == 0
        fault = {'MOBILITY_FAULTS': json.dumps({'point': 'assignment.before_commit', 'occurrence': 1, 'action': action}),
                 'MOBILITY_FAULT_STATE': str(directory / 'fault.json')}
        faulty = services(environment={'MOBILITY_DATABASE_PATH': str(directory / 'payments.sqlite'),
                                      'MOBILITY_PROVIDER_STATE_PATH': str(directory / 'provider.sqlite'),
                                      'MOBILITY_NOW': '2026-11-19T08:00:00Z', **fault})
        assert faulty.wait_ready(), 'R21 must support the documented assignment.before_commit fault control'
        if action == 'raise_io_error':
            assert respond(faulty, near, offer['id'], 'accept')[0] == 503
            assert trip(faulty, owner['id'], requested['id'])[2] == before
            assert offers(faulty, near)[2] == {'items': [offer]}
            faulty.process.terminate()
            assert faulty.process.wait(timeout=5) == 0
        else:
            with pytest.raises(OSError):
                respond(faulty, near, offer['id'], 'accept')
            assert faulty.process.wait(timeout=5) == 75
        recovered = start(services, directory, extra=fault)
        assert trip(recovered, owner['id'], requested['id'])[2] == before
        assert offers(recovered, near)[2] == {'items': [offer]}
        assert respond(recovered, near, offer['id'], 'accept')[0] == 200
        assert respond(recovered, near, offer['id'], 'accept')[0] == 200
        assert trip(recovered, owner['id'], requested['id'])[2]['driver_id'] == near['id']
        assert offers(recovered, near)[2] == {'items': []}
        second = new_trip(recovered, owner)
        assert dispatch(recovered, owner, second['id'])[0] == 409

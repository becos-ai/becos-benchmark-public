"""R26 UTC schedule instants, inclusive windows and no early reservation."""
from test_r04 import PIN, register
from test_r05 import driver
from test_r09 import setup_driver, search
from test_r10 import ROUTE
from test_r12 import offers
from test_r17 import inspect
from test_r22 import start


def create(service, owner, pickup_at='2026-11-19T10:00:00Z', route=None):
    return service.request('/scheduled-rides', 'POST', {**(route or ROUTE), 'pickup_at': pickup_at},
                           headers=service.owner_headers('rider', owner['id'], PIN))


def get(service, owner, identifier):
    return service.request(f'/scheduled-rides/{identifier}', headers=service.owner_headers('rider', owner['id'], PIN))


def cancel(service, owner, identifier):
    return service.request(f'/scheduled-rides/{identifier}/cancel', 'POST', {}, headers=service.owner_headers('rider', owner['id'], PIN))


def rider(service):
    status, _, owner = register(service)
    assert status == 201
    return owner


def test_schedule(services, tmp_path):
    service = start(services, tmp_path)
    owner = rider(service)
    near, _ = setup_driver(service, 1, .001)
    before = search(service, owner)[2]
    status, _, scheduled = create(service, owner)
    assert status == 201
    assert scheduled['id'] and scheduled['rider_id'] == owner['id']
    assert scheduled['status'] == 'scheduled' and scheduled['pickup_at'] == '2026-11-19T10:00:00Z'
    assert scheduled['pickup'] == ROUTE['pickup'] and scheduled['dropoff'] == ROUTE['dropoff']
    assert get(service, owner, scheduled['id'])[2] == scheduled
    assert offers(service, near)[2] == {'items': []}
    assert search(service, owner)[2] == before
    assert inspect(services, tmp_path) == {'operations': [], 'calls': []}
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    recovered = start(services, tmp_path)
    assert get(recovered, owner, scheduled['id'])[2] == scheduled


def test_invalid_schedule(services, tmp_path):
    service = start(services, tmp_path)
    owner = rider(service)
    near, _ = setup_driver(service, 1, .001)
    for timestamp in ('2026-11-19T10:00:00', '2026-11-19T07:00:00Z', 'invalid', None, 123):
        assert create(service, owner, timestamp)[0] == 422
    for route in ({'pickup': {'lat': 91, 'lon': 0}, 'dropoff': ROUTE['dropoff']},
                  {'pickup': ROUTE['pickup'], 'dropoff': {'lat': 0, 'lon': 181}},
                  {'pickup': ROUTE['pickup'], 'dropoff': ROUTE['pickup']}):
        assert create(service, owner, route=route)[0] == 422
    assert service.request('/scheduled-rides', 'POST', {**ROUTE, 'pickup_at': '2026-11-19T10:00:00Z'})[0] == 401
    actor = driver(service, 'other-driver@example.test')
    assert service.request('/scheduled-rides', 'POST', {**ROUTE, 'pickup_at': '2026-11-19T10:00:00Z'},
                           headers=service.owner_headers('driver', actor['id'], PIN))[0] == 403
    assert offers(service, near)[2] == {'items': []}
    assert inspect(services, tmp_path) == {'operations': [], 'calls': []}


def test_schedule_boundaries(services, tmp_path):
    service = start(services, tmp_path)
    owner = rider(service)
    for spellings, expected in ((('2026-11-19T08:15:00Z', '2026-11-19T09:15:00+01:00'), '2026-11-19T08:15:00Z'),
                                (('2026-11-26T08:00:00Z', '2026-11-26T03:00:00-05:00'), '2026-11-26T08:00:00Z')):
        for timestamp in spellings:
            status, _, scheduled = create(service, owner, timestamp)
            assert status == 201 and scheduled['pickup_at'] == expected
            assert get(service, owner, scheduled['id'])[2]['pickup_at'] == expected
    for timestamp in ('2026-11-19T08:14:59.999999Z', '2026-11-26T08:00:00.000001Z'):
        assert create(service, owner, timestamp)[0] == 422


def test_scheduled_cancel(services, tmp_path):
    service = start(services, tmp_path)
    owner = rider(service)
    near, _ = setup_driver(service, 1, .001)
    status, _, scheduled = create(service, owner)
    assert status == 201
    status, _, other = register(service, 'unrelated@example.test')
    assert status == 201
    assert get(service, other, scheduled['id'])[0] == 403
    assert cancel(service, other, scheduled['id'])[0] == 403
    status, _, cancelled = cancel(service, owner, scheduled['id'])
    assert status == 200 and cancelled['status'] == 'cancelled'
    assert cancelled['pickup'] == scheduled['pickup'] and cancelled['dropoff'] == scheduled['dropoff']
    assert cancel(service, owner, scheduled['id'])[2] == cancelled
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    recovered = start(services, tmp_path)
    assert get(recovered, owner, scheduled['id'])[2] == cancelled
    assert cancel(recovered, owner, scheduled['id'])[2] == cancelled
    assert offers(recovered, near)[2] == {'items': []}
    assert inspect(services, tmp_path) == {'operations': [], 'calls': []}

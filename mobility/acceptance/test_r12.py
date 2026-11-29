"""R12 nearest dispatch, stable offers and exclusive current reservations."""
from test_r04 import PIN, register
from test_r09 import setup_driver, search
from test_r10 import create as quote
from test_r11 import book, trip
from test_r08 import put


def start(services, tmp_path, now='2026-11-19T08:00:00Z'):
    service = services(environment={'MOBILITY_DATABASE_PATH': str(tmp_path / 'dispatch.sqlite'), 'MOBILITY_NOW': now})
    assert service.wait_ready()
    return service


def new_trip(service, owner):
    status, _, price = quote(service, owner['id'])
    assert status == 201
    status, _, requested = book(service, owner['id'], price['id'])
    assert status == 201
    return requested


def setup(service):
    status, _, owner = register(service)
    assert status == 201
    return owner, new_trip(service, owner)


def dispatch(service, owner, trip_id):
    return service.request(f'/trips/{trip_id}/dispatch', 'POST', {},
                           headers=service.owner_headers('rider', owner['id'], PIN))


def offers(service, owner):
    return service.request(f"/drivers/{owner['id']}/offers", headers=service.owner_headers('driver', owner['id'], PIN))


def test_dispatch(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested = setup(service)
    near, _ = setup_driver(service, 1, .001)
    far, _ = setup_driver(service, 2, .002)
    status, _, offer = dispatch(service, owner, requested['id'])
    assert status == 200
    assert offer['trip_id'] == requested['id'] and offer['driver_id'] == near['id']
    assert offer['status'] == 'offered' and offer['expires_at'] == '2026-11-19T08:00:30Z'
    status, _, current = trip(service, owner['id'], requested['id'])
    assert status == 200 and current['status'] == 'requested'
    assert current['driver_id'] is None and current['offer_id'] == offer['id']
    assert offers(service, near)[2] == {'items': [offer]}
    assert offers(service, far)[2] == {'items': []}
    assert service.request(f"/trips/{requested['id']}", headers=service.owner_headers('driver', near['id'], PIN))[2] == current
    second = new_trip(service, owner)
    status, _, other_offer = dispatch(service, owner, second['id'])
    assert status == 200 and other_offer['driver_id'] == far['id']


def test_unauthorized_dispatch(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested = setup(service)
    status, _, other = register(service, 'other@example.test')
    assert status == 201
    near, _ = setup_driver(service, 1, .001)
    assert dispatch(service, other, requested['id'])[0] == 403
    assert dispatch(service, owner, 'missing_trip')[0] == 404
    assert offers(service, near)[2] == {'items': []}
    assert trip(service, owner['id'], requested['id'])[2]['offer_id'] is None
    assert dispatch(service, owner, requested['id'])[0] == 200


def test_deterministic_tie(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested = setup(service)
    first, _ = setup_driver(service, 1, .001)
    second, _ = setup_driver(service, 2, .001)
    status, _, offer = dispatch(service, owner, requested['id'])
    assert status == 200 and offer['driver_id'] == min(first['id'], second['id'])
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    restarted = start(services, tmp_path, now='2026-11-19T08:00:10Z')
    for _ in range(3):
        assert dispatch(restarted, owner, requested['id'])[2] == offer
    assert offers(restarted, first if first['id'] == offer['driver_id'] else second)[2] == {'items': [offer]}


def test_no_driver(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested = setup(service)
    for _ in range(2):
        status, _, error = dispatch(service, owner, requested['id'])
        assert status == 409 and error['error']['code'] == 'no_driver_available'
    near, _ = setup_driver(service, 1, .001, at='2026-11-19T07:57:59Z')
    assert dispatch(service, owner, requested['id'])[0] == 409
    assert put(service, near['id'], 0, .001)[0] == 200
    assert dispatch(service, owner, requested['id'])[0] == 200
    second = new_trip(service, owner)
    status, _, error = dispatch(service, owner, second['id'])
    assert status == 409 and error['error']['code'] == 'no_driver_available'
    assert trip(service, owner['id'], second['id'])[2]['status'] == 'requested'
    assert trip(service, owner['id'], second['id'])[2]['driver_id'] is None
    assert search(service, owner)[2] == {'items': []}

"""R09 search eligibility, role boundaries and unrounded radius membership."""
import math
from conftest import OPERATOR_ID, OPERATOR_PIN
from test_r04 import PIN, register
from test_r05 import driver, vehicle, select
from test_r07 import availability
from test_r08 import put


def start(services, tmp_path, now='2026-11-19T08:00:00Z'):
    service = services(environment={'MOBILITY_DATABASE_PATH': str(tmp_path / 'nearby.sqlite'), 'MOBILITY_NOW': now})
    assert service.wait_ready()
    return service


def setup_driver(service, number, lon, state='online', at='2026-11-19T08:00:00Z'):
    owner = driver(service, f'driver{number}@example.test')
    status, _, car = vehicle(service, owner['id'], f'car-{number}')
    assert status == 201
    assert select(service, owner['id'], car['id'])[0] == 200
    assert availability(service, owner['id'], state)[0] == 200
    if lon is not None:
        assert put(service, owner['id'], 0, lon, at)[0] == 200
    return owner, car


def rider(service):
    status, _, owner = register(service)
    assert status == 201
    return owner


def search(service, owner, query='lat=0&lon=0&radius_m=5000'):
    return service.request('/drivers/nearby?' + query,
                           headers=service.owner_headers('rider', owner['id'], PIN))


def test_nearby_search(services, tmp_path):
    service = start(services, tmp_path)
    owner = rider(service)
    first, first_car = setup_driver(service, 1, .001)
    second, second_car = setup_driver(service, 2, .002)
    tied, tied_car = setup_driver(service, 3, .001)
    setup_driver(service, 4, .0001, state='offline')
    setup_driver(service, 5, None)
    setup_driver(service, 6, .0001, at='2026-11-19T07:57:59Z')
    status, _, body = search(service, owner)
    assert status == 200 and set(body) == {'items'}
    expected = sorted([first['id'], tied['id']]) + [second['id']]
    assert [item['driver_id'] for item in body['items']] == expected
    cars = {first['id']: first_car['id'], second['id']: second_car['id'], tied['id']: tied_car['id']}
    assert all(item['vehicle_id'] == cars[item['driver_id']] for item in body['items'])
    assert all(set(item) == {'driver_id', 'vehicle_id', 'distance_m'} for item in body['items'])
    operator_headers = service.owner_headers('operator', OPERATOR_ID, OPERATOR_PIN)
    assert service.request('/drivers/nearby?lat=0&lon=0&radius_m=5000', headers=operator_headers)[2] == body


def test_invalid_search(services, tmp_path):
    service = start(services, tmp_path)
    owner = rider(service)
    for query in ('lat=91&lon=0&radius_m=1', 'lat=0&lon=181&radius_m=1', 'lat=0&lon=0&radius_m=0',
                  'lat=0&lon=0&radius_m=-1', 'lat=nan&lon=0&radius_m=1', 'lat=0&lon=0&radius_m=inf',
                  'lat=0&lon=0&radius_m=1&unexpected=true'):
        assert search(service, owner, query)[0] == 422
    assert service.request('/drivers/nearby?lat=0&lon=0&radius_m=1')[0] == 401
    driver_owner = driver(service, 'driver@example.test')
    headers = service.owner_headers('driver', driver_owner['id'], PIN)
    assert service.request('/drivers/nearby?lat=0&lon=0&radius_m=1', headers=headers)[0] == 403


def test_radius_boundary(services, tmp_path):
    service = start(services, tmp_path)
    owner = rider(service)
    driver_owner, car = setup_driver(service, 1, .01)
    status, _, body = search(service, owner)
    assert status == 200 and len(body['items']) == 1
    distance = body['items'][0]['distance_m']
    assert abs(distance - math.radians(.01) * 6371008.8) < 1e-9
    assert len(search(service, owner, f'lat=0&lon=0&radius_m={distance!r}')[2]['items']) == 1
    assert search(service, owner, f'lat=0&lon=0&radius_m={distance-0.0001!r}')[2] == {'items': []}


def test_availability_change(services, tmp_path):
    service = start(services, tmp_path)
    owner = rider(service)
    driver_owner, car = setup_driver(service, 1, .001)
    assert len(search(service, owner)[2]['items']) == 1
    headers = service.owner_headers('driver', driver_owner['id'], PIN)
    assert service.request(f"/vehicles/{car['id']}", 'PATCH',
                           {'plate': car['plate'], 'capacity': 4, 'category': 'basic', 'active': False}, headers=headers)[0] == 200
    assert search(service, owner)[2] == {'items': []}
    status, _, fresh_car = vehicle(service, driver_owner['id'], 'replacement')
    assert status == 201
    assert select(service, driver_owner['id'], fresh_car['id'])[0] == 200
    assert availability(service, driver_owner['id'], 'online')[0] == 200
    assert len(search(service, owner)[2]['items']) == 1
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    restarted = start(services, tmp_path, now='2026-11-19T08:02:01Z')
    assert search(restarted, owner)[0] == 200
    assert search(restarted, owner)[2] == {'items': []}

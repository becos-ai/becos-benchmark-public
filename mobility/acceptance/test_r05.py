"""R05 driver/vehicle registration and immutable ownership via HTTP."""
from test_r04 import PIN, no_credentials
from conftest import PHASE


def start(services, tmp_path):
    service = services(environment={'MOBILITY_DATABASE_PATH': str(tmp_path / 'drivers.sqlite')})
    assert service.wait_ready(), 'Prior service/storage features must work'
    return service


def driver(service, email):
    status, _, body = service.request('/drivers', 'POST', {'name': 'Driver', 'email': email, 'pin': PIN})
    assert status == 201
    no_credentials(body)
    return body


def vehicle(service, driver_id, plate, active=True):
    return service.request(f'/drivers/{driver_id}/vehicles', 'POST',
                           {'plate': plate, 'capacity': 4, 'category': 'basic', 'active': active},
                           headers=service.owner_headers('driver', driver_id, PIN))


def select(service, driver_id, vehicle_id):
    return service.request(f'/drivers/{driver_id}/active-vehicle', 'PATCH', {'vehicle_id': vehicle_id},
                           headers=service.owner_headers('driver', driver_id, PIN))


def profile(service, driver_id):
    return service.request(f'/drivers/{driver_id}', headers=service.owner_headers('driver', driver_id, PIN))


def test_registration(services, tmp_path):
    service = start(services, tmp_path)
    owner = driver(service, 'driver@example.test')
    assert owner['active_vehicle_id'] is None
    status, _, car = vehicle(service, owner['id'], ' Plate-01 ')
    assert status == 201
    assert car['driver_id'] == owner['id']
    assert car['plate'] == 'plate-01'
    assert car['capacity'] == 4 and car['category'] == 'basic' and car['active'] is True
    assert select(service, owner['id'], car['id'])[0] == 200
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    restarted = start(services, tmp_path)
    status, _, result = profile(restarted, owner['id'])
    assert status == 200 and result['active_vehicle_id'] == car['id']
    no_credentials(result)
    # Selecting the persisted vehicle again verifies it survived, not just a stale ID.
    assert select(restarted, owner['id'], car['id'])[0] == 200


def test_invalid_vehicle(services, tmp_path):
    service = start(services, tmp_path)
    owner = driver(service, 'driver@example.test')
    base = {'plate': 'unique-plate', 'capacity': 4, 'category': 'basic'}
    for update in ({'capacity': 0}, {'capacity': -1}, {'capacity': 1.5}, {'capacity': True}, {'category': 'unknown'}):
        assert service.request(f"/drivers/{owner['id']}/vehicles", 'POST', {**base, **update},
                               headers=service.owner_headers('driver', owner['id'], PIN))[0] == 422
    status, _, car = vehicle(service, owner['id'], 'unique-plate')
    assert status == 201, 'Invalid vehicles must not reserve the plate'
    assert vehicle(service, owner['id'], ' UNIQUE-PLATE ')[0] == 409
    assert select(service, owner['id'], car['id'])[0] == 200
    assert profile(service, owner['id'])[2]['active_vehicle_id'] == car['id']


def test_ownership(services, tmp_path):
    service = start(services, tmp_path)
    first = driver(service, 'first@example.test')
    second = driver(service, 'second@example.test')
    status, _, first_car = vehicle(service, first['id'], 'first-car')
    assert status == 201
    status, _, second_car = vehicle(service, second['id'], 'second-car')
    assert status == 201
    assert select(service, first['id'], first_car['id'])[0] == 200
    assert select(service, second['id'], second_car['id'])[0] == 200
    assert select(service, first['id'], second_car['id'])[0] == (403 if PHASE >= 6 else 409)
    assert profile(service, first['id'])[2]['active_vehicle_id'] == first_car['id']
    assert profile(service, second['id'])[2]['active_vehicle_id'] == second_car['id']


def test_inactive_selection(services, tmp_path):
    service = start(services, tmp_path)
    owner = driver(service, 'driver@example.test')
    status, _, active = vehicle(service, owner['id'], 'active')
    assert status == 201
    assert select(service, owner['id'], active['id'])[0] == 200
    status, _, inactive = vehicle(service, owner['id'], 'inactive', active=False)
    assert status == 201
    assert select(service, owner['id'], inactive['id'])[0] == 409
    assert profile(service, owner['id'])[2]['active_vehicle_id'] == active['id']
    # The published update route can deactivate the old vehicle and activate the other.
    status, _, updated = service.request(f"/vehicles/{active['id']}", 'PATCH',
                                         {'plate': 'active', 'capacity': 4, 'category': 'basic', 'active': False},
                                         headers=service.owner_headers('driver', owner['id'], PIN))
    assert status == 200 and updated['active'] is False
    assert select(service, owner['id'], inactive['id'])[0] == 409

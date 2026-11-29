"""R07 availability; assignment-dependent assertion remains inactive until R13."""
from test_r04 import PIN
from test_r05 import driver, vehicle, select, profile


def start(services, tmp_path):
    service = services(environment={'MOBILITY_DATABASE_PATH': str(tmp_path / 'availability.sqlite')})
    assert service.wait_ready()
    return service


def availability(service, identifier, status, actor=None):
    return service.request(f'/drivers/{identifier}/availability', 'PATCH', {'status': status},
                           headers=service.owner_headers('driver', actor or identifier, PIN))


def eligible(service):
    owner = driver(service, 'driver@example.test')
    status, _, car = vehicle(service, owner['id'], 'fixture-car')
    assert status == 201
    assert select(service, owner['id'], car['id'])[0] == 200
    return owner


def test_availability(services, tmp_path):
    service = start(services, tmp_path)
    owner = eligible(service)
    assert profile(service, owner['id'])[2]['availability'] == 'offline'
    for state in ('online', 'offline', 'online', 'online'):
        status, _, result = availability(service, owner['id'], state)
        assert status == 200 and result['availability'] == state
        assert profile(service, owner['id'])[2]['availability'] == state


def test_no_vehicle(services, tmp_path):
    service = start(services, tmp_path)
    owner = driver(service, 'driver@example.test')
    assert availability(service, owner['id'], 'online')[0] == 409
    assert profile(service, owner['id'])[2]['availability'] == 'offline'
    assert availability(service, owner['id'], 'unknown')[0] == 422
    status, _, inactive = vehicle(service, owner['id'], 'inactive', active=False)
    assert status == 201
    assert select(service, owner['id'], inactive['id'])[0] == 409
    assert availability(service, owner['id'], 'online')[0] == 409
    assert availability(service, owner['id'], 'offline')[0] == 200


def test_owner_only(services, tmp_path):
    service = start(services, tmp_path)
    owner = eligible(service)
    other = driver(service, 'other@example.test')
    assert availability(service, owner['id'], 'online', actor=other['id'])[0] == 403
    assert profile(service, owner['id'])[2]['availability'] == 'offline'


def test_restart(services, tmp_path):
    service = start(services, tmp_path)
    owner = eligible(service)
    assert availability(service, owner['id'], 'online')[0] == 200
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    restarted = start(services, tmp_path)
    assert profile(restarted, owner['id'])[2]['availability'] == 'online'
    assert availability(restarted, owner['id'], 'offline')[0] == 200

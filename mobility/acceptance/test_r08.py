"""R08 location updates and deterministic freshness boundaries."""
from test_r04 import PIN
from test_r05 import driver


def start(services, tmp_path, now='2026-11-19T08:00:00Z'):
    service = services(environment={'MOBILITY_DATABASE_PATH': str(tmp_path / 'locations.sqlite'), 'MOBILITY_NOW': now})
    assert service.wait_ready()
    return service


def location(service, identifier, method='GET', body=None):
    return service.request(f'/drivers/{identifier}/location', method, body,
                           headers=service.owner_headers('driver', identifier, PIN))


def put(service, identifier, lat=0, lon=0, at='2026-11-19T08:00:00Z'):
    return location(service, identifier, 'PUT', {'position': {'lat': lat, 'lon': lon}, 'recorded_at': at})


def test_location_update(services, tmp_path):
    service = start(services, tmp_path)
    owner = driver(service, 'driver@example.test')
    status, _, result = put(service, owner['id'], 12.5, -45.25, '2026-11-19T10:00:00+02:00')
    assert status == 200
    assert result == {'driver_id': owner['id'], 'position': {'lat': 12.5, 'lon': -45.25},
                      'recorded_at': '2026-11-19T08:00:00Z', 'fresh': True, 'ignored': False}
    assert location(service, owner['id'])[2] == result


def test_bad_coordinates(services, tmp_path):
    service = start(services, tmp_path)
    owner = driver(service, 'driver@example.test')
    status, _, valid = put(service, owner['id'])
    assert status == 200
    for lat, lon, timestamp in ((91, 0, '2026-11-19T08:00:00Z'), (0, 181, '2026-11-19T08:00:00Z'),
                                (0, 0, '2026-11-19T08:00:00'), (0, 0, '2026-11-19T08:00:01Z')):
        assert put(service, owner['id'], lat, lon, timestamp)[0] == 422
        assert location(service, owner['id'])[2] == valid


def test_freshness_boundary(services, tmp_path):
    service = start(services, tmp_path)
    owner = driver(service, 'driver@example.test')
    assert put(service, owner['id'])[0] == 200
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    for now, fresh in (('2026-11-19T08:02:00Z', True), ('2026-11-19T08:02:01Z', False)):
        restarted = start(services, tmp_path, now)
        status, _, result = location(restarted, owner['id'])
        assert status == 200 and result['fresh'] is fresh
        restarted.process.terminate()
        assert restarted.process.wait(timeout=5) == 0


def test_out_of_order(services, tmp_path):
    service = start(services, tmp_path)
    owner = driver(service, 'driver@example.test')
    status, _, valid = put(service, owner['id'], 1, 2)
    assert status == 200
    status, _, ignored = put(service, owner['id'], 3, 4, '2026-11-19T07:59:59Z')
    assert status == 200 and ignored == {**valid, 'ignored': True}
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    restarted = start(services, tmp_path)
    assert location(restarted, owner['id'])[2] == valid

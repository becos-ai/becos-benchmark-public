"""R04 rider profiles, validation, privacy and durability through public APIs."""
import json
from conftest import PHASE


PIN = 'synthetic-pin-642813'


def start(services, tmp_path):
    service = services(environment={'MOBILITY_DATABASE_PATH': str(tmp_path / 'riders.sqlite')})
    assert service.wait_ready(), 'Reference predecessor must already support service startup'
    return service


def register(service, email='rider@example.test', name='Rider'):
    return service.request('/riders', 'POST', {'name': name, 'email': email, 'pin': PIN})


def private(service, identifier, method='GET', body=None, actor=None):
    headers = service.owner_headers('rider', actor or identifier, PIN)
    return service.request(f'/riders/{identifier}', method, body, headers=headers)


def no_credentials(body):
    text = json.dumps(body).lower()
    assert PIN not in text
    assert all(word not in text for word in ('pin_hash', 'pin_salt', 'password', 'credential'))
    assert 'pin' not in body


def test_register_update(services, tmp_path):
    service = start(services, tmp_path)
    status, _, body = register(service, email=' Rider@Example.Test ', name=' Rider ')
    assert status == 201
    assert set(body) == {'id', 'name', 'email'}
    assert body['id'] and isinstance(body['id'], str)
    assert body['name'] == 'Rider'
    assert body['email'] == 'rider@example.test'
    no_credentials(body)
    status, _, updated = private(service, body['id'], 'PATCH', {'name': ' New name '})
    assert status == 200
    assert updated == {**body, 'name': 'New name'}
    assert private(service, body['id'])[2] == updated
    no_credentials(updated)


def test_invalid_input(services, tmp_path):
    service = start(services, tmp_path)
    for index, change in enumerate(({'name': '   '}, {'email': 'not-an-email'}, {'pin': '12345'})):
        valid = {'name': 'Rider', 'email': f'valid{index}@example.test', 'pin': PIN}
        status, _, body = service.request('/riders', 'POST', {**valid, **change})
        assert status == 422
        no_credentials(body)
        assert service.request('/riders', 'POST', valid)[0] == 201, 'Invalid registration must not reserve an email'
    assert register(service, 'VALID0@EXAMPLE.TEST')[0] == 409


def test_missing_profile(services, tmp_path):
    service = start(services, tmp_path)
    actor = register(service, 'actor@example.test')[2]['id'] if PHASE >= 6 else None
    for method, body in (('GET', None), ('PATCH', {'name': 'New name'}), ('GET', None)):
        status, _, error = private(service, 'unknown_opaque_id', method, body, actor=actor)
        assert status == 404
        assert set(error) == {'error'}
    # A missing lookup cannot accidentally reserve registration identity/state.
    assert register(service)[0] == 201


def test_durability(services, tmp_path):
    service = start(services, tmp_path)
    status, _, first = register(service, 'one@example.test', 'One')
    assert status == 201
    status, _, second = register(service, 'two@example.test', 'Two')
    assert status == 201
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    restarted = start(services, tmp_path)
    assert private(restarted, first['id'])[2] == first
    status, _, body = private(restarted, first['id'], 'PATCH', {'name': 'Must roll back', 'email': 'TWO@example.test'})
    assert status == 409
    no_credentials(body)
    assert private(restarted, first['id'])[2] == first
    assert private(restarted, second['id'])[2] == second

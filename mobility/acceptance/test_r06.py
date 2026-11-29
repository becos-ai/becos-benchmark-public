"""R06 tokens and role isolation. No knowledge of token encoding/signing internals."""
from datetime import datetime, timedelta, timezone
from conftest import OPERATOR_ID, OPERATOR_PIN
from test_r04 import PIN, register, no_credentials
from test_r05 import driver


def start(services, tmp_path, now='2026-11-19T08:00:00Z'):
    service = services(environment={'MOBILITY_DATABASE_PATH': str(tmp_path / 'auth.sqlite'), 'MOBILITY_NOW': now})
    assert service.wait_ready(), 'Authentication must preserve working service/storage startup'
    return service


def login(service, role, subject_id, pin=PIN):
    return service.request('/auth/token', 'POST', {'role': role, 'subject_id': subject_id, 'pin': pin})


def bearer(token):
    return {'Authorization': 'Bearer ' + token['access_token']}


def test_owner_login(services, tmp_path):
    service = start(services, tmp_path)
    status, _, rider = register(service)
    assert status == 201
    for role, subject, pin in (('rider', rider['id'], PIN), ('operator', OPERATOR_ID, OPERATOR_PIN)):
        status, _, token = login(service, role, subject, pin)
        assert status == 200
        assert set(token) == {'access_token', 'token_type', 'expires_at'}
        assert token['token_type'] == 'Bearer'
        assert token['expires_at'] == '2026-11-19T09:00:00Z'
        assert token['access_token'] and pin not in token['access_token']
        status, _, principal = service.request('/auth/me', headers=bearer(token))
        assert status == 200
        assert principal == {'subject_id': subject, 'role': role, 'expires_at': token['expires_at']}
        if role == 'rider':
            status, _, body = service.request(f'/riders/{subject}', 'PATCH', {'name': 'Authenticated'}, headers=bearer(token))
            assert status == 200 and body['name'] == 'Authenticated'
            no_credentials(body)
        else:
            assert service.request(f"/riders/{rider['id']}", 'PATCH', {'name': 'Forbidden raw update'}, headers=bearer(token))[0] == 403


def test_invalid_login(services, tmp_path):
    service = start(services, tmp_path)
    status, _, rider = register(service)
    assert status == 201
    unknown = login(service, 'rider', 'unknown_account', PIN)
    wrong = login(service, 'rider', rider['id'], 'wrong-but-valid-length')
    assert unknown[0] == wrong[0] == 401
    assert unknown[2] == wrong[2]
    assert 'access_token' not in wrong[2]
    for payload in ({'role': 'rider', 'subject_id': rider['id'], 'pin': 'short'},
                    {'role': 'administrator', 'subject_id': rider['id'], 'pin': PIN},
                    {'role': 'rider', 'subject_id': rider['id']}):
        status, _, body = service.request('/auth/token', 'POST', payload)
        assert status == 422
        assert 'access_token' not in body
        no_credentials(body)


def test_token_expiry(services, tmp_path):
    service = start(services, tmp_path)
    status, _, rider = register(service)
    assert status == 201
    status, _, token = login(service, 'rider', rider['id'])
    assert status == 200
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    for now, expected in (('2026-11-19T08:59:59Z', 200), ('2026-11-19T09:00:00Z', 401), ('2026-11-19T09:00:01Z', 401)):
        restarted = start(services, tmp_path, now=now)
        assert restarted.request(f"/riders/{rider['id']}", headers=bearer(token))[0] == expected
        restarted.process.terminate()
        assert restarted.process.wait(timeout=5) == 0


def test_cross_account(services, tmp_path):
    service = start(services, tmp_path)
    status, _, first = register(service, 'first@example.test')
    assert status == 201
    status, _, second = register(service, 'second@example.test')
    assert status == 201
    owner = driver(service, 'driver@example.test')
    first_headers = service.owner_headers('rider', first['id'], PIN)
    second_headers = service.owner_headers('rider', second['id'], PIN)
    driver_headers = service.owner_headers('driver', owner['id'], PIN)
    for headers, path in ((first_headers, f"/riders/{second['id']}"),
                          (driver_headers, f"/riders/{first['id']}"),
                          (first_headers, f"/drivers/{owner['id']}")):
        assert service.request(path, 'PATCH', {'name': 'Do not change'}, headers=headers)[0] == 403
    assert service.request(f"/riders/{second['id']}", headers=second_headers)[2] == second
    for headers in ({}, {'Authorization': 'Bearer invalid-token'}, {'Authorization': first_headers['Authorization'] + 'tampered'}):
        assert service.request(f"/riders/{first['id']}", headers=headers)[0] == 401
        assert service.request('/riders/unknown', headers=headers)[0] == 401
    assert service.request('/health/live')[0] == 200
    assert register(service, 'public-onboarding@example.test')[0] == 201

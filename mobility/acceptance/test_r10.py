"""R10 pinned quotes; the booking-use assertion activates separately at R11."""
from test_r04 import PIN, register
from test_r05 import driver


ROUTE = {'pickup': {'lat': 0, 'lon': 0}, 'dropoff': {'lat': 0, 'lon': .01}}


def start(services, tmp_path, now='2026-11-19T08:00:00Z', flags=()):
    service = services(flags=flags, environment={'MOBILITY_DATABASE_PATH': str(tmp_path / 'quotes.sqlite'), 'MOBILITY_NOW': now})
    assert service.wait_ready()
    return service


def create(service, identifier, route=None):
    return service.request('/quotes', 'POST', route or ROUTE,
                           headers=service.owner_headers('rider', identifier, PIN))


def get(service, identifier, quote_id):
    return service.request(f'/quotes/{quote_id}', headers=service.owner_headers('rider', identifier, PIN))


def test_quote_price(services, tmp_path):
    service = start(services, tmp_path)
    status, _, owner = register(service)
    assert status == 201
    status, _, quote = create(service, owner['id'])
    assert status == 201
    assert quote['rider_id'] == owner['id']
    assert quote['pickup'] == ROUTE['pickup'] and quote['dropoff'] == ROUTE['dropoff']
    assert quote['total_cents'] == 311 and quote['distance_m'] == 1112
    assert quote['base_cents'] == 200 and quote['distance_cents'] == 111 and quote['minimum_cents'] == 300
    assert quote['currency'] == 'USD' and quote['expires_at'] == '2026-11-19T08:05:00Z'
    assert quote['expired'] is False
    assert get(service, owner['id'], quote['id'])[2] == quote


def test_invalid_route(services, tmp_path):
    service = start(services, tmp_path)
    status, _, owner = register(service)
    assert status == 201
    for route in ({'pickup': {'lat': 91, 'lon': 0}, 'dropoff': ROUTE['dropoff']},
                  {'pickup': ROUTE['pickup'], 'dropoff': {'lat': 0, 'lon': 181}},
                  {'pickup': ROUTE['pickup'], 'dropoff': ROUTE['pickup']}):
        assert create(service, owner['id'], route)[0] == 422
    assert service.request('/quotes', 'POST', ROUTE)[0] == 401
    driver_owner = driver(service, 'driver@example.test')
    assert service.request('/quotes', 'POST', ROUTE,
                           headers=service.owner_headers('driver', driver_owner['id'], PIN))[0] == 403
    assert create(service, owner['id'])[0] == 201


def test_quote_ownership(services, tmp_path):
    service = start(services, tmp_path)
    status, _, first = register(service, 'first@example.test')
    assert status == 201
    status, _, second = register(service, 'second@example.test')
    assert status == 201
    status, _, quote = create(service, first['id'])
    assert status == 201
    assert get(service, second['id'], quote['id'])[0] == 403
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    config = tmp_path / 'pricing.json'
    config.write_text('{"base_cents":999,"cents_per_km":999,"minimum_cents":999}')
    restarted = start(services, tmp_path, flags=('--config', str(config)))
    assert get(restarted, first['id'], quote['id'])[2] == quote
    status, _, new_quote = create(restarted, first['id'])
    assert status == 201 and new_quote['total_cents'] != quote['total_cents']


def test_expiry_metadata(services, tmp_path):
    service = start(services, tmp_path)
    status, _, owner = register(service)
    assert status == 201
    status, _, quote = create(service, owner['id'])
    assert status == 201
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    for now, expired in (('2026-11-19T08:04:59Z', False), ('2026-11-19T08:05:00Z', True), ('2026-11-19T08:05:01Z', True)):
        restarted = start(services, tmp_path, now)
        status, _, result = get(restarted, owner['id'], quote['id'])
        assert status == 200 and result == {**quote, 'expired': expired}
        restarted.process.terminate()
        assert restarted.process.wait(timeout=5) == 0

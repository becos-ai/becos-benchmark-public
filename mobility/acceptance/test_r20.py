"""R20 recorded receipt components, successful refunds and historical prices."""
import json
import re

from conftest import OPERATOR_ID, OPERATOR_PIN
from test_r04 import PIN, register
from test_r10 import create as quote
from test_r12 import setup
from test_r15 import cancel
from test_r17 import start, authorize, capture, complete, assign, inspect
from test_r19 import refund


def receipt(service, owner, trip_id, headers=None):
    return service.request(f'/trips/{trip_id}/receipt',
                           headers=headers if headers is not None else service.owner_headers('rider', owner['id'], PIN))


def paid(service):
    owner, requested = setup(service)
    status, _, authorized = authorize(service, owner, requested['id'])
    assert status == 201
    near, _ = complete(service, owner, requested)
    status, _, captured = capture(service, owner, authorized['id'])
    assert status == 200
    return owner, requested, captured, near


def check(body, trip_id, captured, refunded):
    assert set(body) == {'trip_id', 'currency', 'lines', 'captured_cents', 'refunded_cents', 'net_paid_cents'}
    assert body['trip_id'] == trip_id and body['currency'] == 'USD'
    assert body['captured_cents'] == captured and body['refunded_cents'] == refunded
    assert body['net_paid_cents'] == captured - refunded
    assert body['lines']
    for line in body['lines']:
        assert set(line) == {'kind', 'amount_cents'}
        assert isinstance(line['kind'], str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', line['kind'])
        assert type(line['amount_cents']) is int
    assert sum(line['amount_cents'] for line in body['lines']) == captured


def test_receipt(services, tmp_path):
    for name, minimum in (('ordinary', 300), ('minimum', 500)):
        directory = tmp_path / name
        directory.mkdir()
        config = directory / 'pricing.json'
        config.write_text(json.dumps({'minimum_cents': minimum}))
        control = directory / 'scenarios.json'
        control.write_text(json.dumps({'rules': [{'kind': 'refund', 'ordinal': 2, 'outcome': 'declined'},
                                                 {'kind': 'refund', 'ordinal': 3, 'outcome': 'unknown_committed'}]}))
        service = services(flags=('--config', str(config)), environment={
            'MOBILITY_DATABASE_PATH': str(directory / 'payments.sqlite'),
            'MOBILITY_PROVIDER_STATE_PATH': str(directory / 'provider.sqlite'),
            'MOBILITY_NOW': '2026-11-19T08:00:00Z', 'MOBILITY_FAKE_SCENARIOS': str(control)})
        assert service.wait_ready()
        owner, requested, charged, _ = paid(service)
        assert refund(service, owner, charged['id'], 101, 'partial-refund')[0] == 201
        status, _, original = receipt(service, owner, requested['id'])
        assert status == 200
        check(original, requested['id'], requested['fare_cents'], 101)
        amounts = [line['amount_cents'] for line in original['lines']]
        assert 200 in amounts and 111 in amounts, 'Itemize accepted base and distance components, not just a fare total'
        if minimum == 500:
            assert 189 in amounts, 'Itemize the minimum-fare adjustment without double-counting the minimum'
        assert len({line['kind'] for line in original['lines']}) == len(original['lines'])
        assert refund(service, owner, charged['id'], 10, 'declined-refund')[0] == 409
        assert refund(service, owner, charged['id'], 20, 'pending-refund')[0] == 503
        before = inspect(services, directory)
        assert receipt(service, owner, requested['id'])[2] == original, 'Failed and pending refunds do not reduce net paid'
        assert inspect(services, directory) == before, 'Reading receipts must not call or reconcile provider operations'
        assert refund(service, owner, charged['id'], 20, 'pending-refund')[0] == 201
        check(receipt(service, owner, requested['id'])[2], requested['id'], requested['fare_cents'], 121)


def test_receipt_access(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, _, near = paid(service)
    status, _, original = receipt(service, owner, requested['id'])
    assert status == 200
    status, _, other = register(service, 'unrelated@example.test')
    assert status == 201
    for headers, expected in ((service.owner_headers('rider', other['id'], PIN), 403),
                              (service.owner_headers('driver', near['id'], PIN), 403), ({}, 401)):
        status, _, body = receipt(service, owner, requested['id'], headers=headers)
        assert status == expected and set(body) == {'error'}
        assert not any(key in body['error'] for key in ('lines', 'captured_cents', 'refunded_cents', 'net_paid_cents'))
    finance = service.owner_headers('operator', OPERATOR_ID, OPERATOR_PIN)
    assert receipt(service, owner, requested['id'], headers=finance)[2] == original
    assert receipt(service, owner, 'missing-trip')[0] == 404


def test_cancelled_receipt(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested = setup(service)
    assign(service, owner, requested)
    status, _, authorized = authorize(service, owner, requested['id'])
    assert status == 201
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    service = start(services, tmp_path, now='2026-11-19T08:02:00Z')
    assert cancel(service, owner, requested['id'])[2]['cancellation_fee_cents'] == 100
    assert capture(service, owner, authorized['id'])[2]['captured_cents'] == 100
    status, _, before = receipt(service, owner, requested['id'])
    assert status == 200
    check(before, requested['id'], 100, 0)
    assert [line['amount_cents'] for line in before['lines'] if line['amount_cents']] == [100], 'Cancellation must not itemize the full original fare'
    assert refund(service, owner, authorized['id'], 40, 'cancel-partial')[0] == 201
    after = receipt(service, owner, requested['id'])[2]
    check(after, requested['id'], 100, 40)
    assert after['lines'] == before['lines']
    assert refund(service, owner, authorized['id'], 60, 'cancel-remaining')[0] == 201
    final = receipt(service, owner, requested['id'])[2]
    check(final, requested['id'], 100, 100)
    assert final['lines'] == before['lines']


def test_historical_price(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, charged, _ = paid(service)
    assert refund(service, owner, charged['id'], 11, 'historical-refund')[0] == 201
    status, _, original = receipt(service, owner, requested['id'])
    assert status == 200
    check(original, requested['id'], 311, 11)
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    config = tmp_path / 'new-pricing.json'
    config.write_text(json.dumps({'base_cents': 900, 'cents_per_km': 500, 'minimum_cents': 2000}))
    recovered = services(flags=('--config', str(config)), environment={
        'MOBILITY_DATABASE_PATH': str(tmp_path / 'payments.sqlite'),
        'MOBILITY_PROVIDER_STATE_PATH': str(tmp_path / 'provider.sqlite'),
        'MOBILITY_NOW': '2026-11-19T09:00:00Z'})
    assert recovered.wait_ready()
    status, _, new_quote = quote(recovered, owner['id'])
    assert status == 201 and new_quote['total_cents'] == 2000, 'Changed settings must actually affect newly requested prices'
    assert receipt(recovered, owner, requested['id'])[2] == original

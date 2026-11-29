"""R19 refunds observed through public HTTP and independent provider inspection."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier
import pytest

from conftest import OPERATOR_ID, OPERATOR_PIN
from test_r04 import PIN, register
from test_r05 import driver
from test_r12 import setup
from test_r17 import authorize, capture, complete, payment, inspect, approved


def start(services, directory, extra=None, rules=None):
    config = directory / 'settings.json'
    config.write_text(json.dumps({'base_cents': 1000, 'cents_per_km': 0, 'minimum_cents': 1000}))
    env = {'MOBILITY_DATABASE_PATH': str(directory / 'payments.sqlite'),
           'MOBILITY_PROVIDER_STATE_PATH': str(directory / 'provider.sqlite'),
           'MOBILITY_NOW': '2026-11-19T08:00:00Z', **(extra or {})}
    if rules:
        control = directory / 'scenarios.json'
        control.write_text(json.dumps({'rules': rules}))
        env['MOBILITY_FAKE_SCENARIOS'] = str(control)
    service = services(flags=('--config', str(config)), environment=env)
    assert service.wait_ready(), 'Prior application features must remain runnable'
    return service


def settled(service):
    owner, requested = setup(service)
    assert requested['fare_cents'] == 1000
    status, _, authorized = authorize(service, owner, requested['id'])
    assert status == 201
    complete(service, owner, requested)
    status, _, result = capture(service, owner, authorized['id'])
    assert status == 200 and result['captured_cents'] == 1000
    return owner, result


def refund(service, owner, identifier, amount, key, headers=None):
    return service.request(f'/payments/{identifier}/refunds', 'POST',
                           {'amount_cents': amount, 'operation_key': key},
                           headers=headers if headers is not None else service.owner_headers('rider', owner['id'], PIN))


def listing(service, owner, identifier):
    status, _, result = service.request(f'/payments/{identifier}/refunds',
                                      headers=service.owner_headers('rider', owner['id'], PIN))
    assert status == 200
    return result['items']


def test_partial_refunds(services, tmp_path):
    service = start(services, tmp_path)
    owner, charged = settled(service)
    status, _, first = refund(service, owner, charged['id'], 300, 'first-refund')
    assert status == 201 and first['status'] == 'succeeded'
    assert first['id'] and first['payment_id'] == charged['id']
    assert first['operation_key'] == 'first-refund' and first['amount_cents'] == 300
    current = payment(service, owner, charged['id'])[2]
    assert current['refunded_cents'] == 300 and current['remaining_refundable_cents'] == 700
    finance = service.owner_headers('operator', OPERATOR_ID, OPERATOR_PIN)
    status, _, second = refund(service, owner, charged['id'], 700, 'second-refund', headers=finance)
    assert status == 201 and second['status'] == 'succeeded' and second['amount_cents'] == 700
    assert second['id'] != first['id']
    assert {item['id'] for item in listing(service, owner, charged['id'])} == {first['id'], second['id']}
    current = payment(service, owner, charged['id'])[2]
    assert current['refunded_cents'] == 1000 and current['remaining_refundable_cents'] == 0
    assert current['captured_cents'] == 1000
    assert sum(item['amount_cents'] for item in approved(inspect(services, tmp_path), 'refund')) == 1000


def test_invalid_refund(services, tmp_path):
    service = start(services, tmp_path)
    owner, charged = settled(service)
    for amount in (0, -1, 1.5, True, '100', None):
        assert refund(service, owner, charged['id'], amount, 'invalid-refund')[0] == 422
    assert refund(service, owner, charged['id'], 1001, 'too-much')[0] == 409
    status, _, other = register(service, 'unrelated@example.test')
    assert status == 201
    assert refund(service, other, charged['id'], 1, 'unrelated')[0] == 403
    actor = driver(service, 'unrelated-driver@example.test')
    assert refund(service, owner, charged['id'], 1, 'driver', headers=service.owner_headers('driver', actor['id'], PIN))[0] == 403
    assert refund(service, owner, charged['id'], 1, 'anonymous', headers={})[0] == 401
    assert listing(service, owner, charged['id']) == []
    assert approved(inspect(services, tmp_path), 'refund') == []
    assert payment(service, owner, charged['id'])[2]['remaining_refundable_cents'] == 1000


def test_refund_replay(services, tmp_path):
    service = start(services, tmp_path)
    owner, charged = settled(service)
    status, _, original = refund(service, owner, charged['id'], 300, 'stable-refund')
    assert status == 201 and original['status'] == 'succeeded'
    before = inspect(services, tmp_path)
    for _ in range(2):
        assert refund(service, owner, charged['id'], 300, 'stable-refund')[2] == original
    assert refund(service, owner, charged['id'], 301, 'stable-refund')[0] == 409
    assert inspect(services, tmp_path) == before, 'Replay/conflict must not query or call the provider'
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    recovered = start(services, tmp_path)
    assert refund(recovered, owner, charged['id'], 300, 'stable-refund')[2] == original
    assert listing(recovered, owner, charged['id']) == [original]
    assert payment(recovered, owner, charged['id'])[2]['refunded_cents'] == 300


def test_concurrent_refunds(services, tmp_path):
    # Establish the introduced HTTP feature before enabling its provider controls,
    # so predecessor failure is a missing API rather than unsupported configuration.
    probe = tmp_path / 'probe'
    probe.mkdir()
    service = start(services, probe)
    owner, charged = settled(service)
    assert refund(service, owner, charged['id'], 1, 'probe-refund')[0] == 201
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    for outcome in ('transient_failure', 'unknown_committed', 'unknown_not_committed', 'declined'):
        directory = tmp_path / outcome
        directory.mkdir()
        rules = [{'kind': 'refund', 'ordinal': 1, 'outcome': outcome}]
        service = start(services, directory, rules=rules)
        owner, charged = settled(service)
        headers = service.owner_headers('rider', owner['id'], PIN)
        barrier = Barrier(2)

        def invoke(key):
            barrier.wait(timeout=5)
            return key, refund(service, owner, charged['id'], 700, key, headers=headers)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(invoke, ('concurrent-a', 'concurrent-b')))
        if outcome == 'declined':
            assert sorted(result[0] for _, result in results) in ([409, 409], [201, 409])
            failed = next(key for key, result in results if result[0] == 409 and result[2]['error']['code'] == 'payment_declined')
            assert refund(service, owner, charged['id'], 700, failed)[0] == 409
            winner = next(key for key in ('concurrent-a', 'concurrent-b') if key != failed)
        else:
            assert sorted(result[0] for _, result in results) == [409, 503], 'Pending uncertain funds must remain reserved'
            winner = next(key for key, result in results if result[0] == 503)
        status, _, successful = refund(service, owner, charged['id'], 700, winner)
        assert status == 201 and successful['status'] == 'succeeded'
        assert refund(service, owner, charged['id'], 700, 'excess-refund')[0] == 409
        assert refund(service, owner, charged['id'], 300, 'remaining-refund')[0] == 201
        assert sum(item['amount_cents'] for item in approved(inspect(services, directory), 'refund')) == 1000
        service.process.terminate()
        assert service.process.wait(timeout=5) == 0
        recovered = start(services, directory, rules=rules)
        current = payment(recovered, owner, charged['id'])[2]
        assert current['refunded_cents'] == 1000 and current['remaining_refundable_cents'] == 0
        assert refund(recovered, owner, charged['id'], 700, winner)[2] == successful
        assert sum(item['amount_cents'] for item in listing(recovered, owner, charged['id']) if item['status'] == 'succeeded') == 1000
        recovered.process.terminate()
        assert recovered.process.wait(timeout=5) == 0
    for action in ('raise_io_error', 'exit_process'):
        directory = tmp_path / action
        directory.mkdir()
        service = start(services, directory)
        owner, charged = settled(service)
        service.process.terminate()
        assert service.process.wait(timeout=5) == 0
        fault = {'MOBILITY_FAULTS': json.dumps({'point': 'payment.after_provider_before_ack', 'occurrence': 1, 'action': action}),
                 'MOBILITY_FAULT_STATE': str(directory / 'fault.json')}
        faulty = start(services, directory, extra=fault)
        if action == 'raise_io_error':
            assert refund(faulty, owner, charged['id'], 700, 'interrupted')[0] == 503
            assert payment(faulty, owner, charged['id'])[2]['refunded_cents'] == 0
            assert refund(faulty, owner, charged['id'], 700, 'blocked')[0] == 409
            faulty.process.terminate()
            assert faulty.process.wait(timeout=5) == 0
        else:
            with pytest.raises(OSError):
                refund(faulty, owner, charged['id'], 700, 'interrupted')
            assert faulty.process.wait(timeout=5) == 75
        recovered = start(services, directory, extra=fault)
        status, _, reconciled = refund(recovered, owner, charged['id'], 700, 'interrupted')
        assert status == 201 and reconciled['status'] == 'succeeded'
        assert len(approved(inspect(services, directory), 'refund')) == 1
        assert payment(recovered, owner, charged['id'])[2]['remaining_refundable_cents'] == 300

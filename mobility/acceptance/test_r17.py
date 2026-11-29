"""R17 fake-provider money movement through public HTTP and fixture inspection CLI."""
import json
import pytest

from test_r04 import PIN
from test_r09 import setup_driver
from test_r12 import setup, dispatch
from test_r13 import respond
from test_r14 import transition
from test_r15 import cancel


def start(services, directory, now='2026-11-19T08:00:00Z', extra=None):
    service = services(environment={'MOBILITY_DATABASE_PATH': str(directory / 'payments.sqlite'),
                                    'MOBILITY_PROVIDER_STATE_PATH': str(directory / 'provider.sqlite'),
                                    'MOBILITY_NOW': now, **(extra or {})})
    assert service.wait_ready(), 'Prior application features must remain runnable'
    return service


def authorize(service, owner, trip_id, key='authorization-key'):
    return service.request(f'/trips/{trip_id}/payments/authorize', 'POST', {'operation_key': key},
                           headers=service.owner_headers('rider', owner['id'], PIN))


def capture(service, owner, payment_id, key='capture-key'):
    return service.request(f'/payments/{payment_id}/capture', 'POST', {'operation_key': key},
                           headers=service.owner_headers('rider', owner['id'], PIN))


def payment(service, owner, payment_id):
    return service.request(f'/payments/{payment_id}', headers=service.owner_headers('rider', owner['id'], PIN))


def inspect(services, directory):
    process = services(command='fixtures', flags=('provider-inspect', '--state', str(directory / 'provider.sqlite')))
    assert process.process.wait(timeout=5) == 0
    body = json.loads(process.output(process.stdout))
    assert set(body) == {'operations', 'calls'}
    return body


def approved(body, kind):
    return [item for item in body['operations'] if item['kind'] == kind and item['outcome'] == 'approved']


def assign(service, owner, requested):
    near, _ = setup_driver(service, 1, .001)
    status, _, offer = dispatch(service, owner, requested['id'])
    assert status == 200
    assert respond(service, near, offer['id'], 'accept')[0] == 200
    return near


def complete(service, owner, requested):
    near = assign(service, owner, requested)
    assert transition(service, near, requested['id'], 'start')[0] == 200
    status, _, result = transition(service, near, requested['id'], 'complete')
    assert status == 200
    return near, result


def test_payment_lifecycle(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested = setup(service)
    status, _, authorized = authorize(service, owner, requested['id'])
    assert status == 201 and authorized['status'] == 'authorized'
    assert authorized['id'] and authorized['provider_id']
    assert authorized['trip_id'] == requested['id'] and authorized['operation_key'] == 'authorization-key'
    assert authorized['authorized_cents'] == requested['fare_cents'] and authorized['captured_cents'] == 0
    assert authorized['currency'] == 'USD'
    complete(service, owner, requested)
    status, _, captured = capture(service, owner, authorized['id'])
    assert status == 200 and captured['status'] == 'captured'
    assert captured['captured_cents'] == requested['fare_cents']
    assert capture(service, owner, authorized['id'])[2] == captured
    assert capture(service, owner, authorized['id'], 'different-capture')[0] == 409
    assert authorize(service, owner, requested['id'])[2] == authorized, 'Authorization replay retains its original success snapshot'
    assert payment(service, owner, authorized['id'])[2] == captured
    state = inspect(services, tmp_path)
    assert len(approved(state, 'authorize')) == len(approved(state, 'capture')) == 1
    assert approved(state, 'capture')[0]['amount_cents'] == requested['fare_cents']


def test_early_capture(services, tmp_path):
    from test_r04 import register
    service = start(services, tmp_path)
    owner, requested = setup(service)
    status, _, authorized = authorize(service, owner, requested['id'])
    assert status == 201
    assert capture(service, owner, authorized['id'])[0] == 409
    near = assign(service, owner, requested)
    assert capture(service, owner, authorized['id'])[0] == 409
    assert transition(service, near, requested['id'], 'start')[0] == 200
    assert capture(service, owner, authorized['id'])[0] == 409
    status, _, other = register(service, 'other@example.test')
    assert status == 201
    assert payment(service, other, authorized['id'])[0] == 403
    assert capture(service, other, authorized['id'])[0] == 403
    assert inspect(services, tmp_path)['operations']
    assert approved(inspect(services, tmp_path), 'capture') == []
    assert payment(service, owner, authorized['id'])[2]['captured_cents'] == 0


def test_cancel_fee(services, tmp_path):
    for name, preauthorize in (('preauthorized', True), ('postauthorized', False), ('free', False)):
        directory = tmp_path / name
        directory.mkdir()
        service = start(services, directory)
        owner, requested = setup(service)
        if preauthorize:
            status, _, authorized = authorize(service, owner, requested['id'])
            assert status == 201
        if name != 'free':
            assign(service, owner, requested)
            service.process.terminate()
            assert service.process.wait(timeout=5) == 0
            service = start(services, directory, now='2026-11-19T08:02:00Z')
        status, _, cancelled = cancel(service, owner, requested['id'])
        assert status == 200
        fee = 0 if name == 'free' else 100
        assert cancelled['cancellation_fee_cents'] == fee
        if not preauthorize:
            status, _, authorized = authorize(service, owner, requested['id'])
            assert status == 201
        status, _, settled = capture(service, owner, authorized['id'])
        assert status == 200 and settled['captured_cents'] == fee
        state = inspect(services, directory)
        assert sum(item['amount_cents'] for item in approved(state, 'capture')) == fee
        if preauthorize:
            assert sum(item['amount_cents'] for item in approved(state, 'void')) == requested['fare_cents'] - fee
        if fee == 0:
            assert approved(state, 'capture') == []


def test_provider_failure(services, tmp_path):
    scenarios = [('decline-authorize', 'authorize', 'declined'), ('decline-capture', 'capture', 'declined'),
                 ('unknown-authorize', 'authorize', 'unknown_committed'),
                 ('absent-authorize', 'authorize', 'unknown_not_committed'),
                 ('transient-authorize', 'authorize', 'transient_failure'),
                 ('unknown-capture', 'capture', 'unknown_committed'),
                 ('absent-capture', 'capture', 'unknown_not_committed')]
    for name, kind, outcome in scenarios:
        directory = tmp_path / name
        directory.mkdir()
        control = directory / 'scenarios.json'
        control.write_text(json.dumps({'rules': [{'kind': kind, 'ordinal': 1, 'outcome': outcome}]}))
        service = start(services, directory, extra={'MOBILITY_FAKE_SCENARIOS': str(control)})
        owner, requested = setup(service)
        if kind == 'authorize':
            invoke = lambda: authorize(service, owner, requested['id'])
        else:
            status, _, authorized = authorize(service, owner, requested['id'])
            assert status == 201
            complete(service, owner, requested)
            invoke = lambda: capture(service, owner, authorized['id'])
        status, _, error = invoke()
        expected_code = 'payment_declined' if outcome == 'declined' else 'provider_unavailable' if outcome == 'transient_failure' else 'provider_outcome_unknown'
        assert status == (409 if outcome == 'declined' else 503)
        assert error['error']['code'] == expected_code
        if outcome == 'declined':
            assert invoke()[0] == 409
            assert approved(inspect(services, directory), 'capture') == []
        else:
            status, _, reconciled = invoke()
            assert status == (201 if kind == 'authorize' else 200)
            assert reconciled['status'] == ('authorized' if kind == 'authorize' else 'captured')
            assert invoke()[2] == reconciled
            assert len(approved(inspect(services, directory), kind)) == 1
        state = inspect(services, directory)
        assert len([item for item in state['operations'] if item['kind'] == kind]) == 1
        if outcome in ('declined', 'unknown_committed'):
            assert len([item for item in state['calls'] if item['kind'] == kind]) == 1
        service.process.terminate()
        assert service.process.wait(timeout=5) == 0
    for action in ('raise_io_error', 'exit_process'):
        directory = tmp_path / action
        directory.mkdir()
        service = start(services, directory)
        owner, requested = setup(service)
        status, _, authorized = authorize(service, owner, requested['id'])
        assert status == 201
        complete(service, owner, requested)
        service.process.terminate()
        assert service.process.wait(timeout=5) == 0
        fault = {'MOBILITY_FAULTS': json.dumps({'point': 'payment.after_provider_before_ack', 'occurrence': 1, 'action': action}),
                 'MOBILITY_FAULT_STATE': str(directory / 'fault.json')}
        faulty = start(services, directory, extra=fault)
        if action == 'raise_io_error':
            assert capture(faulty, owner, authorized['id'])[0] == 503
            assert payment(faulty, owner, authorized['id'])[2]['status'] == 'pending'
            faulty.process.terminate()
            assert faulty.process.wait(timeout=5) == 0
        else:
            with pytest.raises(OSError):
                capture(faulty, owner, authorized['id'])
            assert faulty.process.wait(timeout=5) == 75
        recovered = start(services, directory, extra=fault)
        status, _, settled = capture(recovered, owner, authorized['id'])
        assert status == 200 and settled['captured_cents'] == requested['fare_cents']
        assert len(approved(inspect(services, directory), 'capture')) == 1


def test_repeat_completion_financial_effect(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested = setup(service)
    status, _, authorized = authorize(service, owner, requested['id'])
    assert status == 201
    near, completed = complete(service, owner, requested)
    status, _, captured = capture(service, owner, authorized['id'])
    assert status == 200
    before = inspect(services, tmp_path)
    assert transition(service, near, requested['id'], 'complete')[2] == completed
    assert capture(service, owner, authorized['id'])[2] == captured
    assert payment(service, owner, authorized['id'])[2] == captured
    assert inspect(services, tmp_path) == before


def test_driver_cancel_payment(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested = setup(service)
    near = assign(service, owner, requested)
    status, _, authorized = authorize(service, owner, requested['id'])
    assert status == 201
    status, _, cancelled = cancel(service, near, requested['id'], role='driver')
    assert status == 200 and cancelled['cancellation_fee_cents'] == 0
    assert capture(service, owner, authorized['id'])[2]['captured_cents'] == 0
    assert cancel(service, near, requested['id'], role='driver')[2] == cancelled
    assert capture(service, owner, authorized['id'])[2]['captured_cents'] == 0
    state = inspect(services, tmp_path)
    assert approved(state, 'capture') == []
    assert sum(item['amount_cents'] for item in approved(state, 'void')) == requested['fare_cents']

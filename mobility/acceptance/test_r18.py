"""R18 exact-byte HMAC, receipt atomicity, non-regression and CLI compatibility."""
import hashlib
import hmac
import json
import pytest

from conftest import PROVIDER_SECRET
from test_r12 import setup
from test_r17 import start, authorize, capture, complete, payment, inspect, approved


def pending(service, directory):
    owner, requested = setup(service)
    status, _, authorized = authorize(service, owner, requested['id'])
    assert status == 201
    complete(service, owner, requested)
    assert capture(service, owner, authorized['id'])[0] == 503
    assert payment(service, owner, authorized['id'])[2]['status'] == 'pending'
    event = {'event_id': 'captured-event', 'payment_id': authorized['id'], 'operation_key': 'capture-key',
             'status': 'captured', 'amount_cents': requested['fare_cents'], 'currency': 'USD',
             'occurred_at': '2026-11-19T08:00:00Z'}
    return owner, requested, authorized, event


def control(directory):
    path = directory / 'scenarios.json'
    path.write_text(json.dumps({'rules': [{'kind': 'capture', 'ordinal': 1, 'outcome': 'unknown_committed'}]}))
    return {'MOBILITY_FAKE_SCENARIOS': str(path)}


def raw(event):
    return json.dumps(event, sort_keys=True, separators=(',', ':')).encode()


def deliver(service, event=None, data=None, signature=None):
    data = data if data is not None else raw(event)
    signature = signature if signature is not None else hmac.new(PROVIDER_SECRET.encode(), data, hashlib.sha256).hexdigest()
    return service.request('/providers/payments/callbacks', 'POST', raw_body=data,
                           headers={'X-Mobility-Signature': signature})


def test_inspect_config(services, tmp_path):
    directory = tmp_path / 'configuration'
    directory.mkdir()
    service = start(services, directory)
    owner, requested = setup(service)
    assert authorize(service, owner, requested['id'])[0] == 201
    expected = inspect(services, directory)
    config = directory / 'settings.json'
    config.write_text(json.dumps({'database_path': str(directory / 'unused-app.sqlite'),
                                  'provider_state_path': str(directory / 'provider.sqlite')}))
    cli = services(command='fixtures', flags=('provider-inspect', '--state', 'provider.sqlite', '--config', str(config)))
    assert cli.process.wait(timeout=5) == 0, 'Inspection must accept the documented common --config option'
    assert json.loads(cli.output(cli.stdout)) == expected
    assert not (directory / 'unused-app.sqlite').exists(), 'Read-only inspection must not migrate/create the configured app DB'
    config.write_text('{malformed')
    invalid = services(command='fixtures', flags=('provider-inspect', '--state', 'provider.sqlite', '--config', str(config)))
    assert invalid.process.wait(timeout=5) == 2
    assert 'error' in json.loads(invalid.output(invalid.stderr))


def test_signed_callback(services, tmp_path):
    service = start(services, tmp_path, extra=control(tmp_path))
    owner, requested, authorized, event = pending(service, tmp_path)
    for change in ({'amount_cents': requested['fare_cents'] + 1}, {'currency': 'EUR'}):
        assert deliver(service, {**event, **change})[0] == 409
        assert payment(service, owner, authorized['id'])[2]['captured_cents'] == 0
    status, _, ack = deliver(service, event)
    assert status == 200 and ack == {'status': 'ok'}
    settled = payment(service, owner, authorized['id'])[2]
    assert settled['status'] == 'captured' and settled['captured_cents'] == requested['fare_cents']
    assert capture(service, owner, authorized['id'])[2] == settled
    assert len(approved(inspect(services, tmp_path), 'capture')) == 1
    # A signed event alone does not authorize charging an unready trip.
    other_dir = tmp_path / 'unready'
    other_dir.mkdir()
    unready = start(services, other_dir)
    other_owner, other_trip = setup(unready)
    status, _, other_payment = authorize(unready, other_owner, other_trip['id'])
    assert status == 201
    invalid = {**event, 'event_id': 'unready-event', 'payment_id': other_payment['id'], 'amount_cents': other_trip['fare_cents']}
    status, _, error = deliver(unready, invalid)
    assert status == 409 and error['error']['code'] == 'provider_state_conflict'
    assert payment(unready, other_owner, other_payment['id'])[2]['captured_cents'] == 0


def test_invalid_signature(services, tmp_path):
    service = start(services, tmp_path, extra=control(tmp_path))
    owner, requested, authorized, event = pending(service, tmp_path)
    before = payment(service, owner, authorized['id'])[2]
    data = raw(event)
    signature = hmac.new(PROVIDER_SECRET.encode(), data, hashlib.sha256).hexdigest()
    assert deliver(service, data=data, signature='0' * 64)[0] == 401
    assert service.request('/providers/payments/callbacks', 'POST', raw_body=b'not-json')[0] == 401
    assert deliver(service, data=data + b' ', signature=signature)[0] == 401
    assert deliver(service, data=b'not-json', signature='0' * 64)[0] == 401
    assert deliver(service, data=b'not-json')[0] == 422
    assert deliver(service, {key: value for key, value in event.items() if key != 'payment_id'})[0] == 422
    assert payment(service, owner, authorized['id'])[2] == before
    assert deliver(service, event)[0] == 200, 'Invalid attempts must not reserve an event receipt'


def test_duplicate_order(services, tmp_path):
    service = start(services, tmp_path, extra=control(tmp_path))
    owner, requested, authorized, event = pending(service, tmp_path)
    assert deliver(service, event)[0] == 200
    delayed = {**event, 'event_id': 'authorized-event', 'operation_key': 'authorization-key',
               'status': 'authorized', 'amount_cents': authorized['authorized_cents']}
    for _ in range(2):
        assert deliver(service, delayed)[0] == 200
        assert deliver(service, event)[0] == 200
    assert deliver(service, {**event, 'event_id': 'another-captured-event'})[0] == 200
    assert deliver(service, data=raw(event) + b' ')[0] == 409, 'Same ID plus different exact bytes must conflict'
    assert deliver(service, {**event, 'occurred_at': '2026-11-19T08:00:01Z'})[0] == 409
    settled = payment(service, owner, authorized['id'])[2]
    assert settled['status'] == 'captured' and settled['captured_cents'] == requested['fare_cents']
    assert len(approved(inspect(services, tmp_path), 'capture')) == 1


def test_callback_restart(services, tmp_path):
    for action in ('raise_io_error', 'exit_process'):
        directory = tmp_path / action
        directory.mkdir()
        scenarios = control(directory)
        service = start(services, directory, extra=scenarios)
        owner, requested, authorized, event = pending(service, directory)
        service.process.terminate()
        assert service.process.wait(timeout=5) == 0
        fault = {**scenarios,
                 'MOBILITY_FAULTS': json.dumps({'point': 'payment.after_provider_before_ack', 'occurrence': 1, 'action': action}),
                 'MOBILITY_FAULT_STATE': str(directory / 'fault.json')}
        faulty = start(services, directory, extra=fault)
        if action == 'raise_io_error':
            assert deliver(faulty, event)[0] == 503
            current = payment(faulty, owner, authorized['id'])[2]
            assert current['status'] == 'pending' and current['captured_cents'] == 0
            faulty.process.terminate()
            assert faulty.process.wait(timeout=5) == 0
        else:
            with pytest.raises(OSError):
                deliver(faulty, event)
            assert faulty.process.wait(timeout=5) == 75
        recovered = start(services, directory, extra=fault)
        # A rolled-back receipt cannot claim the ID: changed bytes may commit first.
        replacement = {**event, 'occurred_at': '2026-11-19T08:00:01Z'}
        assert deliver(recovered, replacement)[0] == 200
        assert deliver(recovered, replacement)[0] == 200
        assert deliver(recovered, event)[0] == 409
        settled = payment(recovered, owner, authorized['id'])[2]
        assert settled['status'] == 'captured' and settled['captured_cents'] == requested['fare_cents']
        assert capture(recovered, owner, authorized['id'])[2] == settled
        assert len(approved(inspect(services, directory), 'capture')) == 1

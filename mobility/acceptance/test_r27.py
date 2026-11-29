"""R27 due/cutoff clocks, one linked trip and scheduled worker recovery."""
import json

from test_r09 import setup_driver
from test_r11 import trip
from test_r12 import offers
from test_r13 import respond
from test_r17 import inspect
from test_r22 import start, environment
from test_r24 import recover
from test_r26 import create, get, cancel, rider


def dispatch(services, directory, now, extra=None, expected=0):
    process = services(command='schedules', flags=('dispatch',),
                       environment=environment(directory, {'MOBILITY_NOW': now, **(extra or {})}))
    assert process.process.wait(timeout=5) == expected, 'Scheduled dispatch must support the public worker command'
    return json.loads(process.output(process.stdout if expected == 0 else process.stderr)) if expected != 75 else None


def restart(services, service, directory, now):
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    return start(services, directory, extra={'MOBILITY_NOW': now})


def test_due_dispatch(services, tmp_path):
    service = start(services, tmp_path)
    owner = rider(service)
    status, _, scheduled = create(service, owner, '2026-11-19T08:15:00Z')
    assert status == 201 and scheduled['trip_id'] is None
    now = '2026-11-19T08:10:00Z'
    service = restart(services, service, tmp_path, now)
    near, _ = setup_driver(service, 1, .001, at=now)
    result = dispatch(services, tmp_path, now)
    assert result['processed'] == 1 and result['pending'] == 0
    current = get(service, owner, scheduled['id'])[2]
    assert current['id'] == scheduled['id'] and current['rider_id'] == owner['id']
    assert current['status'] == 'dispatched' and current['trip_id']
    linked = trip(service, owner['id'], current['trip_id'])[2]
    assert linked['status'] == 'requested' and linked['rider_id'] == owner['id'] and linked['offer_id']
    available = offers(service, near)[2]['items']
    assert len(available) == 1 and available[0]['trip_id'] == current['trip_id'] and available[0]['id'] == linked['offer_id']
    assert respond(service, near, available[0]['id'], 'accept')[0] == 200
    assert inspect(services, tmp_path) == {'operations': [], 'calls': []}


def test_not_due(services, tmp_path):
    service = start(services, tmp_path)
    owner = rider(service)
    status, _, scheduled = create(service, owner, '2026-11-19T08:15:00Z')
    assert status == 201
    status, _, cancelled = create(service, owner, '2026-11-19T08:15:00Z')
    assert status == 201 and cancel(service, owner, cancelled['id'])[0] == 200
    now = '2026-11-19T08:09:59.999999Z'
    service = restart(services, service, tmp_path, now)
    near, _ = setup_driver(service, 1, .001, at=now)
    assert dispatch(services, tmp_path, now)['processed'] == 0
    assert get(service, owner, scheduled['id'])[2]['trip_id'] is None
    now = '2026-11-19T08:10:00Z'
    assert dispatch(services, tmp_path, now)['processed'] == 1
    assert get(service, owner, cancelled['id'])[2]['status'] == 'cancelled'
    assert get(service, owner, cancelled['id'])[2]['trip_id'] is None
    assert len(offers(service, near)[2]['items']) == 1


def test_retry_window(services, tmp_path):
    for name, now, expected in (('inclusive', '2026-11-19T08:25:00Z', 'dispatched'),
                                ('outside', '2026-11-19T08:25:00.000001Z', 'unfulfilled')):
        directory = tmp_path / name
        directory.mkdir()
        service = start(services, directory)
        owner = rider(service)
        status, _, scheduled = create(service, owner, '2026-11-19T08:15:00Z')
        assert status == 201
        # First due attempt has no drivers; later work must retain one trip identity.
        first = dispatch(services, directory, '2026-11-19T08:10:00Z')
        assert first['pending'] == 1
        initial_trip_id = get(service, owner, scheduled['id'])[2]['trip_id']
        service = restart(services, service, directory, now)
        near, _ = setup_driver(service, 1, .001, at=now)
        dispatch(services, directory, now)
        current = get(service, owner, scheduled['id'])[2]
        assert current['status'] == expected
        if initial_trip_id is not None:
            assert current['trip_id'] == initial_trip_id
        if expected == 'dispatched':
            assert len(offers(service, near)[2]['items']) == 1
        else:
            assert offers(service, near)[2] == {'items': []}
        assert inspect(services, directory) == {'operations': [], 'calls': []}
        assert dispatch(services, directory, now)['processed'] == 0
        service.process.terminate()
        assert service.process.wait(timeout=5) == 0


def test_scheduled_recovery(services, tmp_path):
    for action, code in (('raise_io_error', 2), ('exit_process', 75)):
        directory = tmp_path / action
        directory.mkdir()
        service = start(services, directory)
        owner = rider(service)
        status, _, scheduled = create(service, owner, '2026-11-19T08:15:00Z')
        assert status == 201
        now = '2026-11-19T08:10:00Z'
        service = restart(services, service, directory, now)
        near, _ = setup_driver(service, 1, .001, at=now)
        fault = {'MOBILITY_FAULTS': json.dumps({'point': 'booking.before_commit', 'occurrence': 1, 'action': action}),
                 'MOBILITY_FAULT_STATE': str(directory / 'fault.json')}
        dispatch(services, directory, now, extra=fault, expected=code)
        # The trip/link share a booking transaction, so failed tentative linkage
        # cannot leave an orphan. Recovery may then safely create the sole trip.
        assert get(service, owner, scheduled['id'])[2]['trip_id'] is None
        assert offers(service, near)[2] == {'items': []}
        assert recover(services, directory, extra={**fault, 'MOBILITY_NOW': now})['pending'] == 0
        recovered = get(service, owner, scheduled['id'])[2]
        assert recovered['status'] == 'dispatched' and recovered['trip_id']
        offer = offers(service, near)[2]['items']
        assert len(offer) == 1 and offer[0]['trip_id'] == recovered['trip_id']
        assert dispatch(services, directory, now, extra=fault)['processed'] == 0
        assert recover(services, directory, extra={**fault, 'MOBILITY_NOW': now})['processed'] == 0
        assert get(service, owner, scheduled['id'])[2] == recovered
        assert offers(service, near)[2]['items'] == offer

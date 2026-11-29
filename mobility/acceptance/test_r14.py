"""R14 lifecycle. Cancellation/financial/event assertions activate separately later."""
from test_r04 import PIN
from test_r11 import trip
from test_r12 import start, new_trip, dispatch
from test_r13 import offered, respond


def transition(service, owner, identifier, action):
    return service.request(f'/trips/{identifier}/{action}', 'POST', {},
                           headers=service.owner_headers('driver', owner['id'], PIN))


def assigned(service):
    owner, requested, near, _, offer = offered(service)
    assert respond(service, near, offer['id'], 'accept')[0] == 200
    return owner, requested, near


def test_complete_trip(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, near = assigned(service)
    status, _, running = transition(service, near, requested['id'], 'start')
    assert status == 200 and running['status'] == 'in_progress'
    assert running['started_at'] == '2026-11-19T08:00:00Z' and running['completed_at'] is None
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    restarted = start(services, tmp_path, now='2026-11-19T08:00:20Z')
    status, _, completed = transition(restarted, near, requested['id'], 'complete')
    assert status == 200 and completed['status'] == 'completed'
    assert completed['started_at'] == running['started_at']
    assert completed['completed_at'] == '2026-11-19T08:00:20Z'
    assert completed['fare_cents'] == requested['fare_cents'] and completed['driver_id'] == near['id']
    next_trip = new_trip(restarted, owner)
    status, _, next_offer = dispatch(restarted, owner, next_trip['id'])
    assert status == 200 and next_offer['driver_id'] == near['id'], 'Completion releases the driver'


def test_invalid_transition(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, near, far, offer = offered(service, two=True)
    for action in ('start', 'complete'):
        assert transition(service, near, requested['id'], action)[0] == 409
    assert respond(service, near, offer['id'], 'accept')[0] == 200
    for action in ('start', 'complete'):
        assert transition(service, far, requested['id'], action)[0] == 403
    assert transition(service, near, requested['id'], 'complete')[0] == 409
    current = trip(service, owner['id'], requested['id'])[2]
    assert current['status'] == 'assigned' and current['started_at'] is None and current['completed_at'] is None


def test_repeat_completion(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, near = assigned(service)
    assert transition(service, near, requested['id'], 'start')[0] == 200
    status, _, original = transition(service, near, requested['id'], 'complete')
    assert status == 200
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    restarted = start(services, tmp_path, now='2026-11-19T08:00:20Z')
    for _ in range(2):
        assert transition(restarted, near, requested['id'], 'complete')[2] == original
    assert trip(restarted, owner['id'], requested['id'])[2] == original
    assert transition(restarted, near, requested['id'], 'start')[0] == 409


def test_restart_mid_trip(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, near = assigned(service)
    status, _, running = transition(service, near, requested['id'], 'start')
    assert status == 200
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    restarted = start(services, tmp_path, now='2026-11-19T08:00:10Z')
    assert trip(restarted, owner['id'], requested['id'])[2] == running
    status, _, completed = transition(restarted, near, requested['id'], 'complete')
    assert status == 200 and completed['started_at'] == running['started_at']
    assert completed['completed_at'] == '2026-11-19T08:00:10Z'
    assert transition(restarted, near, requested['id'], 'complete')[2] == completed

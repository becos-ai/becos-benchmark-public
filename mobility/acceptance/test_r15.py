"""R15 cancellation metadata, fee boundary, release and R14 cancelled-state guard."""
from test_r04 import PIN, register
from test_r08 import put
from test_r09 import setup_driver, search
from test_r11 import trip
from test_r12 import start, setup, dispatch, new_trip, offers
from test_r13 import respond, offered
from test_r14 import assigned, transition


def cancel(service, actor, identifier, role='rider'):
    return service.request(f'/trips/{identifier}/cancel', 'POST', {},
                           headers=service.owner_headers(role, actor['id'], PIN))


def test_rider_cancel(services, tmp_path):
    for with_offer in (False, True):
        directory = tmp_path / str(with_offer)
        directory.mkdir()
        service = start(services, directory)
        owner, requested = setup(service)
        assert requested['cancellation_actor_id'] is None and requested['cancellation_rule'] is None
        if with_offer:
            near, _ = setup_driver(service, 1, .001)
            status, _, offer = dispatch(service, owner, requested['id'])
            assert status == 200
        status, _, cancelled = cancel(service, owner, requested['id'])
        assert status == 200 and cancelled['status'] == 'cancelled'
        assert cancelled['cancellation_fee_cents'] == 0 and cancelled['cancelled_at'] == '2026-11-19T08:00:00Z'
        assert cancelled['cancellation_actor_id'] == owner['id'] and cancelled['cancellation_rule'] == 'requested_free'
        assert cancelled['offer_id'] is None and cancelled['driver_id'] is None
        assert cancel(service, owner, requested['id'])[2] == cancelled
        service.process.terminate()
        assert service.process.wait(timeout=5) == 0
        restarted = start(services, directory, now='2026-11-19T08:00:20Z')
        assert trip(restarted, owner['id'], requested['id'])[2] == cancelled
        assert cancel(restarted, owner, requested['id'])[2] == cancelled
        if with_offer:
            assert offers(restarted, near)[2] == {'items': []}
            assert respond(restarted, near, offer['id'], 'accept')[0] == 409
            replacement_trip = new_trip(restarted, owner)
            status, _, replacement = dispatch(restarted, owner, replacement_trip['id'])
            assert status == 200 and replacement['driver_id'] == near['id']
            assert cancel(restarted, owner, requested['id'])[2] == cancelled
            assert offers(restarted, near)[2] == {'items': [replacement]}


def test_forbidden_cancel(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, near, far, offer = offered(service, two=True)
    assert respond(service, near, offer['id'], 'accept')[0] == 200
    status, _, other = register(service, 'unrelated@example.test')
    assert status == 201
    original = trip(service, owner['id'], requested['id'])[2]
    assert cancel(service, other, requested['id'])[0] == 403
    assert cancel(service, far, requested['id'], role='driver')[0] == 403
    assert trip(service, owner['id'], requested['id'])[2] == original
    status, _, running = transition(service, near, requested['id'], 'start')
    assert status == 200
    for actor, role in ((owner, 'rider'), (near, 'driver')):
        assert cancel(service, actor, requested['id'], role)[0] == 409
    assert trip(service, owner['id'], requested['id'])[2] == running
    status, _, completed = transition(service, near, requested['id'], 'complete')
    assert status == 200
    for actor, role in ((owner, 'rider'), (near, 'driver')):
        assert cancel(service, actor, requested['id'], role)[0] == 409
    assert trip(service, owner['id'], requested['id'])[2] == completed


def test_fee_boundary(services, tmp_path):
    for seconds, now, expected_fee, expected_rule in (
            (119, '2026-11-19T08:01:59Z', 0, 'rider_before_grace'),
            (120, '2026-11-19T08:02:00Z', 100, 'rider_after_grace')):
        directory = tmp_path / str(seconds)
        directory.mkdir()
        service = start(services, directory)
        owner, requested, near = assigned(service)
        initial = trip(service, owner['id'], requested['id'])[2]
        assert initial['cancellation_actor_id'] is None and initial['cancellation_rule'] is None
        service.process.terminate()
        assert service.process.wait(timeout=5) == 0
        restarted = start(services, directory, now=now)
        headers = restarted.owner_headers('rider', owner['id'], PIN)
        assert restarted.request(f"/trips/{requested['id']}/cancel", 'POST',
                                 {'cancellation_actor_id': near['id']}, headers=headers)[0] == 422
        assert trip(restarted, owner['id'], requested['id'])[2] == initial
        status, _, cancelled = cancel(restarted, owner, requested['id'])
        assert status == 200 and cancelled['cancellation_fee_cents'] == expected_fee
        assert cancelled['cancellation_actor_id'] == owner['id']
        assert cancelled['cancellation_rule'] == expected_rule and cancelled['cancelled_at'] == now
        assert cancel(restarted, near, requested['id'], role='driver')[2] == cancelled
        restarted.process.terminate()
        assert restarted.process.wait(timeout=5) == 0
        again = start(services, directory, now=now)
        assert trip(again, owner['id'], requested['id'])[2] == cancelled
        assert cancel(again, owner, requested['id'])[2] == cancelled


def test_driver_cancel(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, near = assigned(service)
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    restarted = start(services, tmp_path, now='2026-11-19T08:02:00Z')
    status, _, cancelled = cancel(restarted, near, requested['id'], role='driver')
    assert status == 200 and cancelled['status'] == 'cancelled' and cancelled['cancellation_fee_cents'] == 0
    assert cancelled['cancellation_actor_id'] == near['id'] and cancelled['cancellation_rule'] == 'driver_free'
    assert cancel(restarted, owner, requested['id'])[2] == cancelled
    restarted.process.terminate()
    assert restarted.process.wait(timeout=5) == 0
    again = start(services, tmp_path, now='2026-11-19T08:02:00Z')
    assert trip(again, owner['id'], requested['id'])[2] == cancelled
    assert put(again, near['id'], 0, .001, '2026-11-19T08:02:00Z')[0] == 200
    assert [item['driver_id'] for item in search(again, owner)[2]['items']] == [near['id']]
    following = new_trip(again, owner)
    assert dispatch(again, owner, following['id'])[2]['driver_id'] == near['id']


def test_cancelled_trip_transition(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, near, far, offer = offered(service, two=True)
    assert respond(service, near, offer['id'], 'accept')[0] == 200
    status, _, cancelled = cancel(service, owner, requested['id'])
    assert status == 200
    for action in ('start', 'complete'):
        assert transition(service, near, requested['id'], action)[0] == 409
        assert transition(service, far, requested['id'], action)[0] == 403
    assert trip(service, owner['id'], requested['id'])[2] == cancelled

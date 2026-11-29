"""R13 offer decisions and R07's newly active assigned-driver eligibility guard."""
from test_r04 import PIN
from test_r07 import availability
from test_r09 import setup_driver, search
from test_r11 import trip
from test_r12 import start, setup, dispatch, new_trip, offers


def respond(service, owner, offer_id, action):
    return service.request(f'/offers/{offer_id}/{action}', 'POST', {},
                           headers=service.owner_headers('driver', owner['id'], PIN))


def offered(service, two=False):
    owner, requested = setup(service)
    near, _ = setup_driver(service, 1, .001)
    far = setup_driver(service, 2, .002)[0] if two else None
    status, _, offer = dispatch(service, owner, requested['id'])
    assert status == 200 and offer['driver_id'] == near['id']
    return owner, requested, near, far, offer


def test_acceptance(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, near, _, offer = offered(service)
    status, _, accepted = respond(service, near, offer['id'], 'accept')
    assert status == 200 and accepted == {**offer, 'status': 'accepted'}
    status, _, current = trip(service, owner['id'], requested['id'])
    assert status == 200 and current['status'] == 'assigned' and current['driver_id'] == near['id']
    assert current['accepted_at'] == '2026-11-19T08:00:00Z'
    assert respond(service, near, offer['id'], 'accept')[2] == accepted
    assert trip(service, owner['id'], requested['id'])[2] == current
    assert offers(service, near)[2] == {'items': []}
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    restarted = start(services, tmp_path, now='2026-11-19T08:00:30Z')
    assert respond(restarted, near, offer['id'], 'accept')[2] == accepted
    assert trip(restarted, owner['id'], requested['id'])[2] == current


def test_wrong_driver(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, near, far, offer = offered(service, two=True)
    for action in ('accept', 'reject'):
        assert respond(service, far, offer['id'], action)[0] == 403
    assert offers(service, near)[2] == {'items': [offer]}
    assert trip(service, owner['id'], requested['id'])[2]['status'] == 'requested'
    assert respond(service, near, offer['id'], 'accept')[0] == 200


def test_offer_expiry(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, near, far, offer = offered(service, two=True)
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    restarted = start(services, tmp_path, now='2026-11-19T08:00:30Z')
    assert respond(restarted, near, offer['id'], 'accept')[0] == 409
    assert offers(restarted, near)[2] == {'items': []}
    status, _, replacement = dispatch(restarted, owner, requested['id'])
    assert status == 200 and replacement['driver_id'] == far['id']
    other_trip = new_trip(restarted, owner)
    status, _, other_offer = dispatch(restarted, owner, other_trip['id'])
    assert status == 200 and other_offer['driver_id'] == near['id']
    assert respond(restarted, near, offer['id'], 'accept')[0] == 409
    assert offers(restarted, near)[2] == {'items': [other_offer]}, 'Old offer replay cannot release a newer reservation'


def test_rejection(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, near, far, offer = offered(service, two=True)
    status, _, rejected = respond(service, near, offer['id'], 'reject')
    assert status == 200 and rejected == {**offer, 'status': 'rejected'}
    assert respond(service, near, offer['id'], 'reject')[2] == rejected
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    restarted = start(services, tmp_path, now='2026-11-19T08:00:05Z')
    status, _, replacement = dispatch(restarted, owner, requested['id'])
    assert status == 200 and replacement['driver_id'] == far['id']
    other_trip = new_trip(restarted, owner)
    status, _, other_offer = dispatch(restarted, owner, other_trip['id'])
    assert status == 200 and other_offer['driver_id'] == near['id']


def test_assigned_not_dispatchable(services, tmp_path):
    service = start(services, tmp_path)
    owner, requested, near, _, offer = offered(service)
    assert respond(service, near, offer['id'], 'accept')[0] == 200
    for state in ('offline', 'online'):
        assert availability(service, near['id'], state)[0] == 200
    assert search(service, owner)[2] == {'items': []}
    other_trip = new_trip(service, owner)
    status, _, error = dispatch(service, owner, other_trip['id'])
    assert status == 409 and error['error']['code'] == 'no_driver_available'
    assert trip(service, owner['id'], requested['id'])[2]['driver_id'] == near['id']

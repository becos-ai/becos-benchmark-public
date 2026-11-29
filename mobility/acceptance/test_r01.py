"""R01: published HTTP/CLI behaviour, including process lifecycle."""
import json
import socket


def test_startup(services, tmp_path):
    service = services()
    assert service.wait_ready(), "R01 requires a runnable service with readiness"
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.suffix != '.log'}
    for path in ("/health/live", "/health/ready", "/health/live"):
        status, content_type, body = service.request(path)
        assert status == 200
        assert content_type.startswith("application/json")
        assert body["status"] == "ok"
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.suffix != '.log'} == before


def test_unknown_route(services):
    service = services()
    assert service.wait_ready(), "R01 requires a runnable service"
    status, content_type, body = service.request("/not-a-real-route")
    assert status == 404
    assert content_type.startswith("application/json")
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    assert all(isinstance(value, str) and value for value in body["error"].values())
    assert "Traceback" not in json.dumps(body)


def test_shutdown(services):
    service = services()
    assert service.wait_ready(), "R01 requires a runnable service"
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    replacement = services(port=service.port)
    assert replacement.wait_ready(), "SIGTERM must release the listening port"


def test_bind_failure(services):
    with socket.socket() as owner:
        owner.bind(("127.0.0.1", 0))
        owner.listen()
        port = owner.getsockname()[1]
        service = services(port=port)
        assert service.process.wait(timeout=5) != 0
        assert '"status": "ok"' not in service.output(service.stdout)
        assert '"status":"ok"' not in service.output(service.stdout)
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            pass
        error = json.loads(service.output(service.stderr))
        assert set(error) == {"error"}
        assert error["error"]["code"]
        assert "Traceback" not in json.dumps(error)

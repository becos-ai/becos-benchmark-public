"""R02 config/clock tests; database-path assertion activates with storage at R03."""
import json
import socket

from conftest import unused_port


def test_precedence(services, tmp_path):
    port = unused_port()
    file_port = unused_port()
    config = tmp_path / 'settings.json'
    config.write_text(json.dumps({'host': '127.0.0.1', 'port': file_port,
                                  'now': '2026-11-19T10:00:00+02:00',
                                  'database_path': 'from-file.sqlite'}))
    service = services(port=port, address_flags=False, flags=('--config', str(config)),
                       environment={'MOBILITY_PORT': str(port), 'MOBILITY_DATABASE_PATH': str(tmp_path / 'from-env.sqlite')})
    assert service.wait_ready(), 'Environment port must override file port'
    assert service.request('/health/ready')[2]['now'] == '2026-11-19T08:00:00Z'
    # CLI overrides environment as well as file; preserve the file clock again.
    service.process.terminate()
    assert service.process.wait(timeout=5) == 0
    cli = services(flags=('--config', str(config)), environment={'MOBILITY_PORT': str(file_port)})
    assert cli.wait_ready(), 'Explicit CLI port must override environment port'
    assert cli.request('/health/ready')[2]['now'] == '2026-11-19T08:00:00Z'


def test_invalid_config(services, tmp_path):
    for index, content in enumerate(('{invalid', '{"port": 0}', '{"port": "bad"}')):
        config = tmp_path / f'invalid-{index}.json'
        config.write_text(content)
        port = unused_port()
        service = services(port=port, address_flags=False, flags=('--config', str(config)),
                           environment={'MOBILITY_HOST': '127.0.0.1'})
        assert not service.wait_ready(), 'Invalid configuration must not listen'
        assert service.process.wait(timeout=5) == 2
        output = service.output(service.stderr)
        error = json.loads(output)
        assert 'error' in error
        assert ('config' if index == 0 else 'port') in error['error']['message'].lower()
        assert 'Traceback' not in output
        assert service.output(service.stdout) == ''


def test_clock_offset(services):
    service = services(environment={'MOBILITY_NOW': '2026-11-19T10:15:30+02:00'})
    assert service.wait_ready(), 'Aware clock configuration must be accepted'
    for _ in range(3):
        assert service.request('/health/ready')[2]['now'] == '2026-11-19T08:15:30Z'


def test_invalid_clock(services):
    for value in ('2026-11-19T10:15:30', 'not-a-date'):
        service = services(environment={'MOBILITY_NOW': value})
        assert not service.wait_ready(), 'Naive/unparseable clocks must be rejected before listening'
        assert service.process.wait(timeout=5) == 2
        output = service.output(service.stderr)
        error = json.loads(output)
        assert 'now' in error['error']['message'].lower()
        assert value not in output
        assert service.output(service.stdout) == ''

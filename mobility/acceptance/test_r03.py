"""R03 migrations and deferred R02 path precedence. SQL names are test-owned only."""
import json
import sqlite3


SENTINEL = 'CREATE TABLE fixture_sentinel(value TEXT); INSERT INTO fixture_sentinel VALUES (\'kept\');'


def fixture_files(tmp_path):
    migrations = tmp_path / 'migrations'
    migrations.mkdir()
    (migrations / '0001_sentinel.sql').write_text(SENTINEL)
    db = tmp_path / 'application.sqlite'
    return migrations, db, {'MOBILITY_DATABASE_PATH': str(db), 'MOBILITY_MIGRATIONS_DIR': str(migrations)}


def migrate(services, env, expected=0, flags=()):
    process = services(command='migrate', environment=env, flags=flags)
    assert process.process.wait(timeout=5) == expected, 'Migration command returned unexpected status'
    if expected == 0:
        return json.loads(process.output(process.stdout))
    assert process.output(process.stdout) == ''
    output = process.output(process.stderr)
    error = json.loads(output)
    assert set(error) == {'error'}
    assert error['error']['code']
    assert 'Traceback' not in output
    return error


def sentinel(db):
    with sqlite3.connect(db) as connection:
        return connection.execute('SELECT value FROM fixture_sentinel').fetchall()


def test_new_database(services, tmp_path):
    migrations, db, env = fixture_files(tmp_path)
    for _ in range(2):
        ready = migrate(services, env)
        assert ready['database'] == 'ready'
        assert ready['schema_version'] == 1
    service = services(environment=env)
    assert service.wait_ready(), 'A migrated database must start successfully'
    assert service.request('/health/ready')[2]['database'] == 'ready'
    assert service.request('/health/ready')[2]['schema_version'] == 1


def test_bad_order(services, tmp_path):
    migrations, db, env = fixture_files(tmp_path)
    migrate(services, env)
    (migrations / '0002_first.sql').write_text('CREATE TABLE fixture_should_not_exist(value TEXT);')
    (migrations / '0002_duplicate.sql').write_text('SELECT 1;')
    error = migrate(services, env, expected=2)
    assert 'duplicate' in error['error']['message'].lower()
    assert sentinel(db) == [('kept',)]
    with sqlite3.connect(db) as connection:
        assert not connection.execute("SELECT name FROM sqlite_master WHERE name = 'fixture_should_not_exist'").fetchall()


def test_restart(services, tmp_path):
    migrations, db, env = fixture_files(tmp_path)
    for _ in range(2):
        service = services(environment=env)
        assert service.wait_ready(), 'Startup must migrate safely without repeating applied migrations'
        assert sentinel(db) == [('kept',)]
        service.process.terminate()
        assert service.process.wait(timeout=5) == 0
        migrate(services, env)
    assert sentinel(db) == [('kept',)]


def test_rollback(services, tmp_path):
    migrations, db, env = fixture_files(tmp_path)
    migrate(services, env)
    failed = migrations / '0002_broken.sql'
    failed.write_text("INSERT INTO fixture_sentinel VALUES ('must-rollback'); INSERT INTO fixture_missing VALUES ('bad');")
    migrate(services, env, expected=2)
    assert sentinel(db) == [('kept',)]
    # Repair only this test-owned migration. A committed version marker would skip it.
    failed.write_text("INSERT INTO fixture_sentinel VALUES ('repaired');")
    assert migrate(services, env)['schema_version'] == 2
    assert sentinel(db) == [('kept',), ('repaired',)]


def test_database_precedence(services, tmp_path):
    migrations, db, env = fixture_files(tmp_path)
    config_dir = tmp_path / 'configuration'
    config_dir.mkdir()
    config = config_dir / 'settings.json'
    config.write_text(json.dumps({'database_path': 'from-file.sqlite', 'now': '2026-11-19T08:00:00Z'}))
    file_db = config_dir / 'from-file.sqlite'
    with sqlite3.connect(file_db) as connection:
        connection.execute('CREATE TABLE fixture_existing(value TEXT)')
        connection.execute("INSERT INTO fixture_existing VALUES ('untouched')")
    env['MOBILITY_DATABASE_PATH'] = 'from-env.sqlite'
    ready = migrate(services, env, flags=('--config', str(config)))
    assert ready['now'] == '2026-11-19T08:00:00Z'
    assert sentinel(config_dir / 'from-env.sqlite') == [('kept',)]
    with sqlite3.connect(file_db) as connection:
        assert connection.execute('SELECT value FROM fixture_existing').fetchall() == [('untouched',)]
        assert not connection.execute("SELECT name FROM sqlite_master WHERE name = 'fixture_sentinel'").fetchall()

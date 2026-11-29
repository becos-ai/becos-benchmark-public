"""Free production-wire and source/grading boundary tests. No live constructor calls."""
import http.client
import hashlib
from http.server import BaseHTTPRequestHandler
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pilot10_gateway import Gate, PIN, inference_handler, local_server
from pilot10_upstream import _transport, openrouter_forward
from pilot10_workspace import classify, copy_source, grade
from pilot10_launch import verify_seed


class LaunchTests(unittest.TestCase):
    def test_seed_verification_binds_exact_source_metadata_and_image(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            def archive(name, files):
                path = directory / name
                with tarfile.open(path, 'w') as bundle:
                    for member_name, content in files.items():
                        member = tarfile.TarInfo(member_name)
                        member.size = len(content)
                        bundle.addfile(member, io.BytesIO(content))
                return path
            source = {'mobility/__main__.py': b'sealed source'}
            metadata = {'mobility.egg-info/PKG-INFO': b'generated metadata'}
            seed = archive('seed.tar', source)
            layout = directory / 'layout.json'
            layout.write_text(json.dumps({'image_id': 'pinned-image',
                'seed_archive_sha256': hashlib.sha256(seed.read_bytes()).hexdigest(),
                'generated_files': {k: hashlib.sha256(v).hexdigest() for k, v in metadata.items()}}))
            actual = archive('actual.tar', {**source, **metadata, '.git/HEAD': b'seed history'})
            self.assertEqual(verify_seed(actual, seed, 'pinned-image', layout)['seed_files'], 1)
            for files in ({**metadata}, {**source}, {**source, **metadata, 'extra.py': b'not allowed'},
                          {**source, **metadata, 'mobility/__main__.py': b'changed'},
                          {**source, **metadata, 'mobility.egg-info/PKG-INFO': b'changed'},
                          {**source, **metadata, 'other.egg-info/PKG-INFO': b'not allowed'}):
                actual = archive('actual.tar', files)
                with self.assertRaises(ValueError):
                    verify_seed(actual, seed, 'pinned-image', layout)
            with self.assertRaises(ValueError):
                verify_seed(actual, seed, 'different-image', layout)
            seed.write_bytes(b'changed seed archive')
            with self.assertRaises(ValueError):
                verify_seed(actual, seed, 'pinned-image', layout)

    def test_real_wire_construction_is_reserved_before_forward_and_settled(self):
        with tempfile.TemporaryDirectory() as directory:
            gate = Gate(journal=Path(directory) / 'journal')
            seen = []
            class Upstream(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass

                def do_POST(self):
                    seen.append((self.path, self.headers.get('Authorization'), gate.inflight is not None))
                    payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                    self.server.payload = payload
                    data = json.dumps({'provider': 'Novita', 'usage': {'prompt_tokens': 50, 'completion_tokens': 2, 'cost': 0.001}}).encode()
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
            try:
                gate.begin('R01')
                with local_server(Upstream) as upstream:
                    transport = _transport('private-upstream-fixture', '127.0.0.1', int(upstream.rsplit(':', 1)[1]), http.client.HTTPConnection)
                    with local_server(inference_handler(gate, 'inference-fixture', transport)) as url:
                        conn = http.client.HTTPConnection('127.0.0.1', int(url.rsplit(':', 1)[1]))
                        body = {'model': 'z-ai/glm-4.6', 'provider': PIN, 'reasoning': {'enabled': True},
                                'usage': {'include': True}, 'messages': [{'role': 'user', 'content': 'public task'}]}
                        conn.request('POST', '/api/v1/chat/completions', json.dumps(body), {'Authorization': 'Bearer inference-fixture'})
                        response = conn.getresponse()
                        self.assertEqual(response.status, 200)
                        response.read()
                        conn.close()
                self.assertEqual(seen, [('/api/v1/chat/completions', 'Bearer private-upstream-fixture', True)])
                self.assertEqual(gate.status()['spent_usd'], '0.001')
                self.assertNotIn('private-upstream-fixture', (Path(directory) / 'journal').read_text())
            finally:
                gate.close()

    def test_wire_transport_does_not_follow_redirects_or_retry(self):
        class Connection:
            instances = []
            def __init__(self, *args, **kwargs):
                self.instances.append(self)
                self.closed = False
            def request(self, *args):
                self.request_args = args
            def getresponse(self):
                return type('Response', (), {'status': 307, 'headers': {'Location': 'https://outside.invalid'}})()
            def close(self):
                self.closed = True
        with _transport('fixture', 'fixed.invalid', 443, Connection)({}, 1) as response:
            self.assertEqual(response.status, 307)
        self.assertEqual(len(Connection.instances), 1)
        self.assertTrue(Connection.instances[0].closed)
        for key in ('', 'bad\r\nheader'):
            with self.assertRaises(ValueError):
                openrouter_forward(key)

    def test_snapshot_filters_environment_but_keeps_untracked_edits_and_git(self):
        source = io.BytesIO()
        with tarfile.open(fileobj=source, mode='w') as bundle:
            for name, content in [('./.venv/bin/python', b'not-source'), ('./mobility/new.py', b'new'),
                                  ('./.git/HEAD', b'ref: refs/heads/main'), ('./.pilot-free-progress', b'R01\n')]:
                member = tarfile.TarInfo(name)
                member.size = len(content)
                bundle.addfile(member, io.BytesIO(content))
        source.seek(0)
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / 'source.tar'
            copy_source(source, archive)
            with tarfile.open(archive) as bundle:
                self.assertEqual(bundle.getnames(), ['mobility/new.py', '.git/HEAD', '.pilot-free-progress'])
                self.assertEqual(bundle.extractfile('mobility/new.py').read(), b'new')
            with self.assertRaises(FileExistsError):
                copy_source(io.BytesIO(source.getvalue()), archive)

    def test_snapshot_rejects_traversal_and_symlinks(self):
        for name, link in [('../escape', False), ('mobility/link', True)]:
            source = io.BytesIO()
            with tarfile.open(fileobj=source, mode='w') as bundle:
                member = tarfile.TarInfo(name)
                if link:
                    member.type, member.linkname = tarfile.SYMTYPE, '/host/private'
                bundle.addfile(member)
            source.seek(0)
            with tempfile.TemporaryDirectory() as directory, self.assertRaises(ValueError):
                copy_source(source, Path(directory) / 'source.tar')

    def test_grade_classification_distinguishes_incompletion_from_broken_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            xml = Path(directory) / 'junit.xml'
            cases = ''.join(f'<testcase classname="test_r01" name="case{i}">{"<failure/>" if i == 0 else ""}</testcase>' for i in range(4))
            xml.write_text('<testsuite>' + cases + '</testsuite>')
            result = classify(xml, 1, 'R01')
            self.assertEqual((result['passed'], result['failed'], result['task_correct']), (3, 1, False))
            self.assertFalse(result['feedback_to_agent'])
            for body, code in [(cases.replace('<failure/>', '<error/>'), 1),
                               (cases.replace('<failure/>', '<skipped/>'), 0), (cases, 0), ('', 0)]:
                xml.write_text('<testsuite>' + body + '</testsuite>')
                with self.assertRaises(ValueError):
                    classify(xml, code, 'R01')

    def test_grading_requires_stopped_coding_container(self):
        with patch('pilot10_workspace.verify', return_value={}), patch('pilot10_workspace.docker') as command:
            command.return_value.stdout = b'[{"State":{"Running":true}}]'
            with self.assertRaisesRegex(ValueError, 'Stop coding container'):
                grade({'package': '/unused', 'container': 'coding'}, 'R01')


if __name__ == '__main__':
    unittest.main()
